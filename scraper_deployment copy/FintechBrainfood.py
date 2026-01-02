# Fintech Brainfood News Scraper
# Fetch news from the Fintech Brainfood blog

import re
import asyncio
import json

from datetime import datetime, timedelta, timezone
from bs4 import BeautifulSoup
from urllib.parse import urljoin
from crawl4ai import AsyncWebCrawler

# Import the centralized snippet generator
from snippetGenerator import generate_gemini_snippet, categorize_article_with_gemini, GEMINI_LIBRARY_AVAILABLE
import os
import dotenv # Added for consistency
dotenv.load_dotenv() # Added for consistency

GEMINI_API_KEY_NEWS = os.getenv("GEMINI_API_KEY") # Ensure it's defined
gemini_api_key = GEMINI_API_KEY_NEWS # Define gemini_api_key for the script

INDEX_PAGES = [
    "https://www.fintechbrainfood.com/",
    "https://www.fintechbrainfood.com/page/2/",
    "https://www.fintechbrainfood.com/page/3/",
    # We might need to add pagination links here later if discovered, e.g., /page/2, /page/3
]
JSON_OUTPUT_FILE = "fintech_brainfood.json"

# ---- helpers ---------------------------------------------------------------

# For Fintech Brainfood, we will initially assume no complex region logic.
# This function can be removed or adapted if categories are found.
# def determine_region_from_url(url: str) -> str:
#     return "General" 

# Content splitting for Fintech Brainfood: Start simple, put all in main_content.
# Revisit if clear delimiters for subcontent (like "Recommended Reading") are found.
def split_main_and_subcontent(original_markdown: str) -> tuple[str, str]:
    if not original_markdown or not isinstance(original_markdown, str):
        print("    [SPLIT_CONTENT] Input markdown is empty or not a string.")
        return "", ""
    print(f"    [SPLIT_CONTENT] Moving all content to main_content. Length: {len(original_markdown)} characters.")
    return original_markdown.strip(), ""

def extract_article_details_from_html_bs(html_content: str, base_url: str, current_index_page_url: str):
    """
    Extracts article URLs, dates, titles, and HTML snippets from Fintech Brainfood HTML content.
    Region is not handled for now.
    Returns list of tuples: (absolute_url, date_str, title, html_snippet)
    """
    matches = []
    print(f"[{current_index_page_url}] Reviewing HTML content with BeautifulSoup...")
    soup = BeautifulSoup(html_content, 'lxml')

    # More specific selector for article cards based on observed structure from fintechbrainfood.com
    # Each article card seems to be a div within a parent div that has specific grid classes.
    # The provided JS paths were like: body > div:nth-child(1) > div > main > div > div.px-4... > div > div > div > div > div.grid... > div:nth-child(X)
    # Let's target the children of the main grid container.
    # The parent of the grid itself: div.px-4.sm\:px-6.pt-0 > div > div > div > div
    # The grid container: div.grid.grid-cols-1.gap-6.md\:grid-cols-2.lg\:grid-cols-3
    # So article cards are direct children `div` of that grid.
    grid_container = soup.select_one("div.grid.grid-cols-1.gap-6.md\:grid-cols-2.lg\:grid-cols-3")
    if grid_container:
        article_cards = grid_container.find_all('div', recursive=False)
    else:
        # Fallback if the specific grid isn't found, broadens the search slightly.
        # This might happen if the class names change subtly or if there are other article list formats.
        print(f"  [{current_index_page_url}] Specific grid container not found, trying broader card selectors...")
        article_cards = soup.select("div.grid > div") # A more general grid child
        if not article_cards:
            article_cards = soup.select("article") # Common semantic tag for articles

    print(f"  [{current_index_page_url}] Found {len(article_cards)} potential article cards.")

    if not article_cards:
        print(f"  [{current_index_page_url}] No article cards found with attempted selectors.")
        return matches

    for i, card in enumerate(article_cards):
        article_url = None
        date_str = None
        title_text = "N/A"
        snippet_text = "N/A"

        # Link and Title Extraction for Fintech Brainfood
        # The title text is often the text of an <a> tag that has an href to the article.
        # It might also be within an <h2> or <h3> inside or next to this <a> tag.
        
        # Look for an <a> tag that seems to be the main link of the card.
        # Prefer links that contain a heading or have significant text.
        potential_link_tags = card.find_all('a', href=True)
        link_tag = None

        if not potential_link_tags:
            print(f"  [{current_index_page_url}] Card {i+1}: No <a> tags with href found. Card HTML: {str(card)[:200]}...")
            continue # Skip this card if no link is found

        # Try to find a link that contains a heading (h2, h3, h4) or is one itself.
        for pt in potential_link_tags:
            # Check if href is likely an article path (e.g., starts with /p/ or is a relative path not pointing to assets)
            href = pt.get('href', '')
            if href.startswith("/p/") or (href.startswith("/") and not any(href.endswith(ext) for ext in ['.jpg', '.png', '.svg', '.css', '.js'])):
                if pt.find(['h2', 'h3', 'h4', 'h1']): # H1 unlikely here but just in case
                    link_tag = pt
                    break
                # If no heading inside, consider it if it has substantial, non-empty text and seems like a primary link
                if pt.get_text(strip=True) and len(pt.get_text(strip=True)) > 10: # Arbitrary length to prefer meaningful links
                    link_tag = pt # Tentatively take this, may be overridden if a better one (with heading) is found
        
        if not link_tag and potential_link_tags: # If no link with heading, take the first plausible link from the card
            for pt in potential_link_tags:
                href = pt.get('href', '')
                if href.startswith("/p/") or (href.startswith("/") and not any(href.endswith(ext) for ext in ['.jpg', '.png', '.svg', '.css', '.js'])):
                    if pt.get_text(strip=True):
                        link_tag = pt
                        break
            if not link_tag: # If still no good link, maybe the first link is the one we need
                 link_tag = potential_link_tags[0]

        if link_tag and link_tag.get('href'):
            raw_url = link_tag['href'].strip()
            if not raw_url.startswith(('http://', 'https://')):
                article_url = urljoin(base_url, raw_url)
            else:
                article_url = raw_url

            # Refined Title Extraction:
            # 1. Look for h1, h2, h3, h4 directly within the link_tag
            title_element = link_tag.find(['h1', 'h2', 'h3', 'h4'])
            if title_element:
                title_text = title_element.get_text(strip=True)
            else:
                # 2. If no heading in link, use the link's own text, if substantial.
                link_text = link_tag.get_text(strip=True)
                if link_text and len(link_text) > 5: # Check for some minimal length
                    title_text = link_text.splitlines()[0] # Take first line if multi-line
                else:
                    # 3. As a further fallback, look for h1-h4 as a direct child of the card, 
                    #    assuming the link was just an image or something without title text.
                    card_title_element = card.find(['h1', 'h2', 'h3', 'h4'])
                    if card_title_element:
                        title_text = card_title_element.get_text(strip=True)

            # Snippet extraction using the provided class attributes relative to the card.
            # class="line-clamp-2 sm:line-clamp-3 text-md font-light font-open_sans"
            snippet_p = card.find('p', class_=lambda c_list: c_list and all(c in c_list.split() for c in ['line-clamp-2', 'text-md', 'font-light', 'font-open_sans']))
            if not snippet_p: # Be more flexible with class matching if exact combo fails
                 snippet_p = card.find('p', class_=lambda c_list: c_list and ('line-clamp-2' in c_list.split() or 'line-clamp-3' in c_list.split()) and 'font-light' in c_list.split())
            if not snippet_p: # Broader fallback to any paragraph if specific classes fail
                snippet_p = card.find('p')

            if snippet_p:
                snippet_text = snippet_p.get_text(strip=True)
        else:
            print(f"  [{current_index_page_url}] Card {i+1}: Could not establish a primary article link. Card HTML: {str(card)[:200]}...")
            # Continue to next card if no link_tag found for URL/Title extraction
            if not link_tag:
                 continue

        # Date extraction
        time_tag = card.find('time', attrs={'datetime': True})
        if time_tag:
            date_str = time_tag['datetime'].strip()
        
        if article_url and date_str and title_text != "N/A" and title_text:
            matches.append((article_url, date_str, title_text, snippet_text))
            print(f"  [{current_index_page_url}] Extracted: URL='{article_url}', Date='{date_str}', Title='{title_text[:50]}...', Snippet='{snippet_text[:70]}...'")
        else:
            print(f"  [{current_index_page_url}] Incomplete extraction for card {i+1} (after refined logic): URL={article_url}, Date={date_str}, Title='{title_text[:50]}...'. Skipping.")
            if not article_url: print(f"    Missing URL for card {i+1} (refined)")
            if not date_str: print(f"    Missing Date for card {i+1} (refined)")
            if title_text == "N/A" or not title_text: print(f"    Missing or empty Title for card {i+1} (refined)")

    if not matches:
        print(f"  [{current_index_page_url}] No complete article details (URL, date, title) extracted after refinement.")
    return matches

def parse_date_from_datetime_attr(date_str: str) -> datetime:
    """Parses YYYY-MM-DDTHH:mm:ss.sssZ date string."""
    try:
        # Handle potential 'Z' for UTC and milliseconds
        if date_str.endswith('Z'):
            date_str = date_str[:-1] + "+00:00"
        
        # Try parsing with milliseconds
        if '.' in date_str:
            return datetime.fromisoformat(date_str)
        else: # Try parsing without milliseconds if not present
            # Ensure there's a timezone for fromisoformat if not ending with Z
            if '+' not in date_str and '-' not in date_str[10:]: # crude check for timezone offset
                 dt_obj = datetime.strptime(date_str, "%Y-%m-%dT%H:%M:%S")
                 return dt_obj.replace(tzinfo=timezone.utc) # Assume UTC if no offset
            return datetime.fromisoformat(date_str)

    except ValueError as e:
        print(f"    [DATE_PARSE_ERROR] Could not parse date: {date_str}. Error: {e}")
        # Fallback for simpler YYYY-MM-DD if ISO parse fails (though less likely for this site)
        try:
            return datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            raise ValueError(f"Unable to parse date string: {date_str} with any known format after all fallbacks.")


# Removed local generate_gemini_snippet function (which had max_length)
# async def generate_gemini_snippet(title: str, content: str, google_api_key: str) -> str:
#     ... (old implementation with max_length) ...

# ---- main ------------------------------------------------------------------
async def crawl_index_and_collect(cutoff_date: datetime):
    # Using a map for deduplication, value is (published_datetime, title, original_html_snippet)
    unique_articles_metadata_map = {} 
    print(f"[SYSTEM] Cutoff date for recent articles: {cutoff_date.strftime('%Y-%m-%d %H:%M:%S %Z')}")

    async with AsyncWebCrawler() as crawler:
        for idx_url in INDEX_PAGES:
            print(f"\n[INDEX PROCESSING] Starting for: {idx_url}")
            try:
                result = await crawler.arun(url=idx_url)
                print(f"  [{idx_url}] Successfully fetched. HTML length: {len(result.html)} chars.")
                
                # extract_article_details_from_html_bs returns: (absolute_url, date_str, title, html_snippet)
                extracted_details_from_page = extract_article_details_from_html_bs(result.html, idx_url, idx_url)

                print(f"  [{idx_url}] Filtering {len(extracted_details_from_page)} extracted articles...")
                for url, date_str_from_attr, title, html_snippet in extracted_details_from_page:
                    try:
                        published_dt = parse_date_from_datetime_attr(date_str_from_attr)
                        print(f"    [{idx_url}] Candidate: URL='{url}', Date(attr)='{date_str_from_attr}', Parsed='{published_dt.strftime('%Y-%m-%d %Z')}', Title='{title[:30]}...'")
                        
                        if published_dt >= cutoff_date:
                            if url not in unique_articles_metadata_map:
                                unique_articles_metadata_map[url] = (published_dt, title, html_snippet)
                                print(f"      ADDED (RECENT & NEW): URL='{url}', Date='{published_dt.strftime('%Y-%m-%d')}', Title='{title[:30]}...'")
                            # No complex region update logic needed here for now, just keep first encounter
                            else:
                                print(f"      [{idx_url}] IGNORED (RECENT BUT URL ALREADY SEEN): URL='{url}', Title='{title[:30]}...'")
                        else:
                            print(f"      [{idx_url}] DISCARDED (OLD): URL='{url}', Title='{title[:30]}...'")
                    except ValueError as e:
                        print(f"    [{idx_url}] ERROR processing article data for URL='{url}'. Error: {e}")
                        continue
            except Exception as e:
                print(f"  [{idx_url}] ERROR processing index page: {e}")
                continue
    
    final_unique_articles_list = []
    for url_key, (pub_dt_val, title_val, html_snip_val) in unique_articles_metadata_map.items():
        final_unique_articles_list.append((url_key, pub_dt_val, title_val, html_snip_val))
    
    sorted_unique_articles = sorted(final_unique_articles_list, key=lambda x: x[1], reverse=True)
    
    print(f"\n[SYSTEM] Total unique recent articles to fetch: {len(sorted_unique_articles)}")
    for u, pd, t, hs in sorted_unique_articles:
        print(f"  - URL: {u} (Date: {pd.strftime('%Y-%m-%d')}, Title: {t[:50]}..., HTML Snippet: {hs[:50]}...)")
    return sorted_unique_articles 

async def crawl_articles(articles_metadata):
    content_by_url = {} 
    if not articles_metadata:
        print("[SYSTEM] No recent articles to crawl for full content.")
        return content_by_url

    print("\n[ARTICLE CRAWLING] Starting to fetch full markdown...")
    async with AsyncWebCrawler() as crawler:
        tasks = []
        # Unpack correctly, no region here
        for url, pub_date, title, original_snippet in articles_metadata: 
            print(f"  Queueing crawl for: {url} (Date: {pub_date.strftime('%Y-%m-%d')}, Title: {title[:30]}...)")
            tasks.append(crawler.arun(url=url)) 
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        print("\n[ARTICLE RESULTS] Processing results...")
        for i, res in enumerate(results):
            # Unpack correctly, no region here
            url, _, _, _ = articles_metadata[i] 
            if isinstance(res, Exception):
                print(f"  ERROR crawling {url}: {res}")
            else:
                original_markdown = res.markdown if isinstance(res.markdown, str) else ""
                print(f"  SUCCESS crawling {url}. Markdown length: {len(original_markdown)} chars.")
                
                related_article_urls = [] # Keep related links logic
                if res.links:
                    for link_info in res.links.get("internal", []):
                        if link_info.get("href"): related_article_urls.append(link_info["href"])
                    for link_info in res.links.get("external", []):
                        if link_info.get("href"): related_article_urls.append(link_info["href"])
                related_article_urls = sorted(list(set(related_article_urls)))

                main_part_raw, sub_part_raw = split_main_and_subcontent(original_markdown)
                
                # Link stripping logic (can be kept or simplified if not needed for Brainfood)
                cleaned_main_part = main_part_raw
                cleaned_sub_part = sub_part_raw
                link_pattern = re.compile(r'\[([^\]]+)\]\(([^)]+)\)') # Note: Escaped for f-string like context if it were one
                related_set_for_cleaning = set(related_article_urls)
                def _strip_links(match):
                    text, url_ = match.group(1), match.group(2)
                    return text if url_ in related_set_for_cleaning else match.group(0)
                if main_part_raw: cleaned_main_part = link_pattern.sub(_strip_links, main_part_raw)
                if sub_part_raw: cleaned_sub_part = link_pattern.sub(_strip_links, sub_part_raw)
                
                content_by_url[url] = {
                    "main_content": cleaned_main_part,
                    "subcontent": cleaned_sub_part, # Will be empty based on current split_main_and_subcontent
                    "related_articles": related_article_urls
                    # No "region" key here
                }
                print(f"    Stored content for {url}. Main (cleaned): {len(cleaned_main_part)} chars, Sub (cleaned): {len(cleaned_sub_part)} chars, Links: {len(related_article_urls)}")
    return content_by_url

async def main(google_api_key: str, cutoff_date: datetime):
    """
    Main function to orchestrate crawling, data extraction, and snippet generation.
    Returns a list of article data dictionaries.
    """
    print(f"--- Starting Fintech Brainfood Scraper (Target: {cutoff_date.strftime('%Y-%m-%d')}) ---")

    if not GEMINI_LIBRARY_AVAILABLE:
        print("FintechBrainfood: Gemini library not available. LLM tasks will be skipped.")

    articles_metadata_from_index = await crawl_index_and_collect(cutoff_date)
    
    if not articles_metadata_from_index:
        print("FintechBrainfood: No new articles found from index pages within the cutoff date. Exiting.")
        return []

    articles_content_map = await crawl_articles(articles_metadata_from_index)

    output_articles_list = []
    if articles_metadata_from_index:
        print(f"\n[SYSTEM] Preparing {len(articles_metadata_from_index)} selected articles for output.")
        
        idx = 1 # Initialize index for article ID, starting from 1
        # articles_metadata_from_index contains tuples of: (item_url, pub_date_obj, item_title, original_html_snippet)
        for item_url, pub_date_obj, item_title, original_html_snippet in articles_metadata_from_index:
            article_content_data = articles_content_map.get(item_url)
            
            main_content_str = "Error: Content not found in map."

            # Determine content and title to use for LLM processing
            title_for_llm = item_title if item_title else "Untitled Article"
            content_for_llm = ""

            if article_content_data:
                main_content_str = article_content_data.get("main_content", "Error: Main content key missing post-crawl.")
                if main_content_str and not main_content_str.startswith("Error:"):
                    content_for_llm = main_content_str
                elif original_html_snippet: 
                    content_for_llm = original_html_snippet
                    print(f"    [LLM_PREP] Main content for '{title_for_llm[:30]}...' invalid. Using original HTML snippet for LLM tasks.")
                else:
                    print(f"    [LLM_PREP] No usable content for LLM for '{title_for_llm[:30]}...'.")
            else:
                print(f"  WARNING: No content map entry for URL {item_url} (Title: {title_for_llm[:30]}). Likely crawl failure or skipped.")
                if original_html_snippet:
                    content_for_llm = original_html_snippet
                    print(f"    [LLM_PREP] Content map failed for '{title_for_llm[:30]}...'. Using original HTML snippet for LLM tasks.")
                else:
                    print(f"    [LLM_PREP] No usable content (map failed, no snippet) for LLM for '{title_for_llm[:30]}...'.")
            
            llm_generated_snippet = "N/A"
            article_type = "N/A"
            coverage_area = "N/A"

            if content_for_llm and title_for_llm != "Untitled Article" and GEMINI_LIBRARY_AVAILABLE and google_api_key:
                print(f"    [SNIPPET] Attempting to generate snippet for '{title_for_llm[:30]}...' with Gemini...")
                try:
                    generated_snippet_value = await generate_gemini_snippet(title_for_llm, content_for_llm, google_api_key)
                    if generated_snippet_value and generated_snippet_value.strip() and generated_snippet_value != "N/A (No content/title for snippet)":
                        llm_generated_snippet = generated_snippet_value
                        print(f"      [SNIPPET] Successfully generated snippet for '{title_for_llm[:30]}...' using Gemini.")
                    else:
                        print(f"      [SNIPPET] Gemini generated an empty, unsuitable, or placeholder snippet for '{title_for_llm[:30]}...'.")
                except Exception as e:
                    print(f"      [SNIPPET] Error generating snippet for '{title_for_llm[:30]}...' with Gemini: {str(e)[:100]}.")

                print(f"    [CATEGORIZER] Attempting to categorize article '{title_for_llm[:30]}...' with Gemini...")
                try:
                    categories = await categorize_article_with_gemini(title_for_llm, content_for_llm, google_api_key)
                    article_type = categories.get("article_type", "N/A")
                    coverage_area = categories.get("coverage_area", "N/A")
                    print(f"      [CATEGORIZER] Successfully categorized '{title_for_llm[:30]}...': Type={article_type}, Area={coverage_area}.")
                except Exception as e:
                    print(f"      [CATEGORIZER] Error categorizing article '{title_for_llm[:30]}...' with Gemini: {str(e)[:100]}.")
            
            elif not GEMINI_LIBRARY_AVAILABLE:
                print(f"    [LLM_TASKS] Gemini library not available for '{title_for_llm[:30]}...'. Skipping snippet and categorization.")
            elif not google_api_key:
                print(f"    [LLM_TASKS] Google API key not provided for '{title_for_llm[:30]}...'. Skipping snippet and categorization.")
            elif not content_for_llm:
                 print(f"    [LLM_TASKS] No content available for LLM for '{title_for_llm[:30]}...'. Skipping snippet and categorization.")
            elif title_for_llm == "Untitled Article":
                 print(f"    [LLM_TASKS] Article title is 'Untitled Article' for '{item_url}'. Skipping snippet and categorization.")

            if llm_generated_snippet == "N/A" and original_html_snippet and isinstance(original_html_snippet, str) and len(original_html_snippet.strip()) >= 10:
                llm_generated_snippet = original_html_snippet.strip()
                print(f"      [SNIPPET_FALLBACK] Used original HTML snippet for '{title_for_llm[:30]}...' as LLM snippet was N/A.")
            
            article_data_item = {
                "id": str(idx),
                "title": title_for_llm,
                "url": item_url,
                "snippet": llm_generated_snippet,
                "article_type": article_type,
                "coverage_area": coverage_area,
                "content": main_content_str, 
                "source": "FintechBrainfood", 
                "published_at": pub_date_obj.isoformat() if pub_date_obj else None,
                "scraped_at": datetime.now(timezone.utc).isoformat(),
                "embedding": "", 
                "related_urls": json.dumps(article_content_data.get("related_articles", []) if article_content_data else []), 
                "title_embedding": "", 
                "snippet_embedding": "", 
                "content_embedding": "" 
            }
            output_articles_list.append(article_data_item)
            print(f"  Processed for output: {item_url} (ID: {idx}, Title: {title_for_llm[:30]}...)")
            idx += 1
    else:
         print("\n[SYSTEM] No articles identified from index pages. Output list will be empty.")

    print(f"--- Fintech Brainfood Scraper Finished. Prepared {len(output_articles_list)} articles. ---")
    return output_articles_list

# Example usage (for testing, if needed)
# if __name__ == "__main__":
#     if not gemini_api_key or gemini_api_key == "YOUR_FALLBACK_API_KEY_HERE_IF_NEEDED":
#         print("The 'gemini_api_key' is not set. Please ensure GEMINI_API_KEY_NEWS is defined or set in your .env file.")
#     else:
#         async def run_test_brainfood():
#             cutoff = datetime.now(timezone.utc) - timedelta(days=7) # Standard 7-day cutoff
#             print(f"TEST (FintechBrainfood): Running with API Key: {'*' * (len(gemini_api_key) - 4) + gemini_api_key[-4:] if gemini_api_key else 'Not Set'}")
#             print(f"TEST (FintechBrainfood): Using cutoff date: {cutoff.strftime('%Y-%m-%d %H:%M:%S %Z')}")
            
#             scraped_data = await main(google_api_key=gemini_api_key, cutoff_date=cutoff)
            
#             if scraped_data:
#                 print(f"TEST (FintechBrainfood): Successfully retrieved {len(scraped_data)} articles.")
#                 print("Data of the first article retrieved:")
#                 try:
#                     print(json.dumps(scraped_data[0], indent=4, ensure_ascii=False))
#                 except IndexError:
#                     print("Scraped data was returned, but it's empty.")
#                 # test_output_file = "fintech_brainfood_test_output.json"
#                 # with open(test_output_file, 'w', encoding='utf-8') as f:
#                 #     json.dump({"articles": scraped_data}, f, ensure_ascii=False, indent=4)
#                 # print(f"TEST (FintechBrainfood): Full data for {len(scraped_data)} articles also available if uncommented to save to {test_output_file}")
#             else:
#                 print("TEST (FintechBrainfood): No articles retrieved within the cutoff period or an error occurred.")

#         asyncio.run(run_test_brainfood())