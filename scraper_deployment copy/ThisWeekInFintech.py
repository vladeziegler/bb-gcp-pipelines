# This week in FinTech
# Fetch news from the This Week in FinTech blog

import re
import asyncio
import json # Added for JSON output
import os
import dotenv # Added for consistency

from datetime import datetime, timedelta, timezone
from bs4 import BeautifulSoup # Added for HTML parsing
from urllib.parse import urljoin # To correctly join relative URLs

from crawl4ai import AsyncWebCrawler, CrawlerRunConfig

# Import the centralized snippet generator
from snippetGenerator import generate_gemini_snippet, categorize_article_with_gemini, GEMINI_LIBRARY_AVAILABLE

dotenv.load_dotenv() # Added for consistency
GEMINI_API_KEY_NEWS = os.getenv("GEMINI_API_KEY")
gemini_api_key = GEMINI_API_KEY_NEWS # Define gemini_api_key for the script

INDEX_PAGES = [
    "https://www.thisweekinfintech.com/",
    "https://www.thisweekinfintech.com/page/2/",
    "https://www.thisweekinfintech.com/tag/europe/",
    "https://www.thisweekinfintech.com/tag/latam/",
    "https://www.thisweekinfintech.com/tag/asia/",
    "https://www.thisweekinfintech.com/tag/fundraises/",
    "https://www.thisweekinfintech.com/tag/us/",
    "https://www.thisweekinfintech.com/tag/signals/"
]
JSON_OUTPUT_FILE = "this_week_in_fintech.json"

# ---- helpers ---------------------------------------------------------------

def determine_region_from_url(url: str) -> str:
    """
    Determines the region/category based on the URL or tag.
    """
    url_lower = url.lower()
    
    if "/tag/europe/" in url_lower:
        return "Europe"
    elif "/tag/latam/" in url_lower:
        return "Latin America"
    elif "/tag/asia/" in url_lower:
        return "Asia"
    elif "/tag/us/" in url_lower:
        return "US & North America"
    elif "/tag/fundraises/" in url_lower:
        return "Fundraises"
    elif "/tag/signals/" in url_lower:
        return "Signals"
    elif "/page/2/" in url_lower or url_lower.endswith("thisweekinfintech.com/"):
        return "Latest"
    else:
        return "General"

# Regex to find the earliest reliable end-of-main-content delimiter for This Week in Fintech
# Updated patterns to match This Week in Fintech content structure
END_OF_MAIN_CONTENT_DELIMITER_RE = re.compile(
    r"^(?P<main_part_raw>.*?)" # Non-greedy capture of main content from the start
    r"(?P<delimiter_found>(?:"  # Start of non-capturing group for OR'ed delimiters
    # General subscription/newsletter footers
    r"|\n\s*(?:Subscribe|Don't miss out|Sign up|Newsletter)"
    # "Subscribe to This Week in Fintech" patterns
    r"|Subscribe to This Week in Fintech"
    # HTML <hr> tag
    r"|<hr\s*/?>"
    # Markdown horizontal rules --- or ***
    r"|\n\s*(?:---|\*\*\*)\s*\n"
    # Footer patterns common in newsletters
    r"|\n\s*(?:###\s*Subscribe|\*\*Subscribe\*\*|SUBSCRIBE:)"
    # Terms/Privacy footer patterns
    r"|Privacy Policy|Terms of Service|Refund & Return Policy"
    r"))" # End of non-capturing group for OR'ed delimiters
    r"(?P<sub_part_raw>.*)$", # Capture everything after the delimiter as sub_part_raw
    re.IGNORECASE | re.MULTILINE | re.UNICODE | re.DOTALL
)

def split_main_and_subcontent(original_markdown: str) -> tuple[str, str]:
    """
    For This Week in Fintech, we'll put all content in main_content since 
    the delimiter patterns aren't working reliably for this site's structure.
    Returns: (main_part_raw, sub_part_raw)
    """
    if not original_markdown or not isinstance(original_markdown, str):
        print("    [SPLIT_CONTENT] Input markdown is empty or not a string.")
        return "", ""
    
    # Since delimiters aren't working well for This Week in Fintech,
    # we'll put all content in main_content and leave subcontent empty
    print(f"    [SPLIT_CONTENT] Moving all content to main_content. Length: {len(original_markdown)} characters.")
    return original_markdown.strip(), ""


# DATE_RE is no longer the primary method for date extraction but can be kept for other potential uses or removed.
# For this revision, we will rely on the <time> tag's datetime attribute.

def extract_article_details_from_html_bs(html_content: str, base_url: str, current_index_page_url: str):
    """
    Extracts article URLs, dates, titles, snippets, and region from HTML content.
    Returns list of tuples: (absolute_url, date_str, title, snippet, region)
    """
    matches = []
    print(f"[{current_index_page_url}] Reviewing HTML content with BeautifulSoup for article links, dates, titles, and snippets...")
    soup = BeautifulSoup(html_content, 'lxml')

    # Determine region from the current index page URL
    page_region = determine_region_from_url(current_index_page_url)

    # Enhanced selectors for This Week in Fintech structure
    article_card_selectors = [
        'article.gh-card.post.large',  # Large featured articles
        'article.gh-card',             # Regular article cards
        'article.post-card',           # Alternative post card structure
        'div.gh-card',                 # Alternative card structure
        'section article'              # Articles within sections
    ]
    all_found_cards_set = set() 

    for selector in article_card_selectors:
        print(f"  [{current_index_page_url}] Trying article selector: '{selector}'")
        selected_cards_for_this_selector = soup.select(selector)
        if selected_cards_for_this_selector:
            print(f"    [{current_index_page_url}] Found {len(selected_cards_for_this_selector)} card(s) with selector '{selector}'")
            for card_element in selected_cards_for_this_selector:
                all_found_cards_set.add(card_element) 
        else:
            print(f"    [{current_index_page_url}] No cards found with selector '{selector}'")
    
    unique_article_cards = list(all_found_cards_set)
    print(f"  [{current_index_page_url}] Total unique article cards found across all selectors: {len(unique_article_cards)}")

    if not unique_article_cards:
        print(f"  [{current_index_page_url}] No article cards found with any of the attempted selectors.")
        return matches

    for i, card in enumerate(unique_article_cards):
        article_url = None
        date_str = None
        title_text = "N/A"
        snippet_text = "N/A"

        # Enhanced link detection for This Week in Fintech structure
        link_tag = card.find('a', class_=['gh-card-link', 'post-card-image-link', 'gh-post-preview-image']) 
        if not link_tag: 
            link_tag = card.find('a', href=True) 
        
        if link_tag and link_tag.get('href'):
            article_url = urljoin(base_url, link_tag['href'].strip())
            
            # Enhanced title extraction with multiple fallback strategies
            title_element = link_tag.select_one('div > header > h3.gh-card-title') 
            if not title_element:
                title_element = link_tag.select_one('header > h3.gh-card-title') 
            if not title_element:
                title_element = link_tag.select_one('h3.gh-card-title') 
            if not title_element:
                title_element = link_tag.select_one('header > h3') 
            if not title_element:
                title_element = link_tag.select_one('h3') 
            if not title_element:
                title_element = link_tag.select_one('h2') 
            
            if title_element:
                title_text = title_element.get_text(strip=True)
            elif link_tag.get_text(strip=True): 
                title_text = link_tag.get_text(strip=True).splitlines()[0] if link_tag.get_text(strip=True) else "N/A"

            # Enhanced snippet extraction
            snippet_element = link_tag.select_one('div > p.gh-card-excerpt')
            if not snippet_element:
                snippet_element = link_tag.select_one('p.gh-card-excerpt')
            if not snippet_element:
                snippet_element = link_tag.select_one('div > div.gh-card-excerpt')
            if not snippet_element:
                snippet_element = link_tag.select_one('.gh-card-excerpt')
            if not snippet_element: 
                # Look for any p tags that might contain excerpts
                link_content_div = link_tag.find('div') 
                if link_content_div:
                    potential_snippets = link_content_div.find_all('p', recursive=True) 
                    for pot_snip in potential_snippets:
                        snippet_text_candidate = pot_snip.get_text(strip=True)
                        if snippet_text_candidate and len(snippet_text_candidate) > 20:  # Reasonable snippet length
                            snippet_element = pot_snip
                            break 
            
            if snippet_element:
                snippet_text = snippet_element.get_text(strip=True)
        else:
            print(f"  [{current_index_page_url}] Unique Card {i+1}: Could not find a primary link <a> tag with href. Card HTML snippet: {str(card)[:200]}...")

        # Enhanced time/date extraction
        time_tag = card.select_one('time.gh-card-date')
        if not time_tag:
            time_tag = card.select_one('time')  # Fallback to any time element
        
        if time_tag and time_tag.get('datetime'):
            date_str = time_tag['datetime'].strip()
        else:
            print(f"  [{current_index_page_url}] Unique Card {i+1} (URL: {article_url}): Could not find <time class='gh-card-date'> with a datetime attribute. Card HTML snippet: {str(card)[:200]}...")

        if article_url and date_str:
            matches.append((article_url, date_str, title_text, snippet_text, page_region))
            print(f"  [{current_index_page_url}] Extracted from Unique Card {i+1}: URL='{article_url}', Date='{date_str}', Title='{title_text[:50]}...', Snippet='{snippet_text[:50]}...', Region='{page_region}'")
        elif article_url:
            print(f"  [{current_index_page_url}] Extracted from Unique Card {i+1}: URL='{article_url}', Title='{title_text[:50]}...', but NO DATE found.")
        elif date_str:
             print(f"  [{current_index_page_url}] Extracted from Unique Card {i+1}: Date='{date_str}', but NO URL or title found.")

    if not matches:
        print(f"  [{current_index_page_url}] No complete article details (URL, date, title, snippet, region) extracted from any unique cards.")
    return matches

def parse_date_from_datetime_attr(date_str: str) -> datetime:
    """Parses YYYY-MM-DD date string."""
    return datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)

# Removed local generate_gemini_snippet function
# async def generate_gemini_snippet(title: str, content: str, google_api_key: str) -> str:
#    ... (old implementation) ...

# ---- main ------------------------------------------------------------------
async def crawl_index_and_collect(cutoff_date: datetime):
    # Use a dictionary to store unique articles by URL
    # Value will be a tuple: (published_datetime, title, original_html_snippet, region)
    unique_articles_metadata_map = {} 
    print(f"[SYSTEM] Cutoff date for recent articles: {cutoff_date.strftime('%Y-%m-%d %H:%M:%S %Z')}")

    async with AsyncWebCrawler() as crawler:
        for idx_url in INDEX_PAGES:
            print(f"\n[INDEX PROCESSING] Starting for: {idx_url}")
            try:
                result = await crawler.arun(url=idx_url)
                print(f"  [{idx_url}] Successfully fetched. HTML content length: {len(result.html)} characters.")
                
                extracted_details_from_page = extract_article_details_from_html_bs(result.html, idx_url, idx_url)

                print(f"  [{idx_url}] Filtering {len(extracted_details_from_page)} extracted articles against cutoff {cutoff_date.strftime('%Y-%m-%d %Z')}...")
                for url, date_str_from_attr, title, html_snippet, current_processing_region in extracted_details_from_page:
                    try:
                        published_dt = parse_date_from_datetime_attr(date_str_from_attr)
                        print(f"    [{idx_url}] Candidate: URL='{url}', Date(attr)='{date_str_from_attr}', Parsed='{published_dt.strftime('%Y-%m-%d %Z')}', Title='{title[:30]}...', Region='{current_processing_region}'")
                        
                        if published_dt >= cutoff_date:
                            # Article is recent
                            if url not in unique_articles_metadata_map:
                                # First time seeing this URL and it's recent
                                unique_articles_metadata_map[url] = (published_dt, title, html_snippet, current_processing_region)
                                print(f"      [{idx_url}] ADDED (RECENT & NEW URL): URL='{url}', Title='{title[:30]}...', Region='{current_processing_region}'")
                            else:
                                # URL already seen and is recent. Check if we need to update the region.
                                existing_published_dt, existing_title, existing_html_snippet, existing_region = unique_articles_metadata_map[url]
                                
                                if existing_region == "Latest" and current_processing_region != "Latest":
                                    # Current encounter has a more specific region, update it.
                                    unique_articles_metadata_map[url] = (existing_published_dt, existing_title, existing_html_snippet, current_processing_region) # Keep other existing data, just update region
                                    print(f"      [{idx_url}] UPDATED REGION (RECENT, URL SEEN): URL='{url}', Title='{title[:30]}...', Old Region='{existing_region}', New Region='{current_processing_region}'")
                                elif existing_region != "Latest" and current_processing_region == "Latest":
                                    # Existing region is specific, current is "Latest". Keep the specific one.
                                    print(f"      [{idx_url}] KEPT EXISTING SPECIFIC REGION (RECENT, URL SEEN): URL='{url}', Title='{title[:30]}...', Existing Region='{existing_region}', Current (Ignored) Region='{current_processing_region}'")
                                elif existing_region == current_processing_region:
                                    # Regions are the same, no action needed
                                    print(f"      [{idx_url}] REGION SAME (RECENT, URL SEEN): URL='{url}', Title='{title[:30]}...', Region='{current_processing_region}'")
                                else: # Both are specific but different, or some other unhandled case. Keep the first specific one encountered if existing isn't 'Latest'.
                                    if current_processing_region != "Latest" and existing_region != "Latest": # Both specific and different, keep first
                                         print(f"      [{idx_url}] KEPT FIRST ENCOUNTERED SPECIFIC REGION (RECENT, URL SEEN): URL='{url}', Title='{title[:30]}...', Existing Region='{existing_region}', Current (Ignored) Region='{current_processing_region}'")
                                    # If existing is specific and current is also specific but different, this case is covered by keeping the first one.
                                    # If existing_region was 'Latest' and current_processing_region is also 'Latest', it's covered by 'REGION SAME'.
                                    # This 'else' primarily handles keeping an already specific region if current_processing_region is also specific but different.
                                    # Fallback: if somehow logic missed, log it without changing, ensuring we don't overwrite specific with generic unintentionally.
                                    print(f"      [{idx_url}] REGION UNCHANGED (COMPLEX CASE, RECENT, URL SEEN): URL='{url}', Title='{title[:30]}...', Existing Region='{existing_region}', Current Region='{current_processing_region}'")

                        else:
                            print(f"      [{idx_url}] DISCARDED (OLD): URL='{url}', Title='{title[:30]}...")
                    except ValueError as e:
                        print(f"    [{idx_url}] ERROR parsing date for URL='{url}', RawDate(attr)='{date_str_from_attr}'. Error: {e}")
                        continue # Continue to the next article in the loop
            except Exception as e:
                print(f"  [{idx_url}] ERROR processing index page: {e}")
                continue # Continue to the next index page
    
    # Convert the dictionary to a list of tuples for sorting and return
    # The structure needs to be (url, published_datetime, title, original_html_snippet, region)
    # to match what crawl_articles expects.
    final_unique_articles_list = []
    for url_key, (pub_dt_val, title_val, html_snip_val, reg_val) in unique_articles_metadata_map.items():
        final_unique_articles_list.append((url_key, pub_dt_val, title_val, html_snip_val, reg_val))
    
    # Sort by publication date, newest first
    sorted_unique_articles = sorted(final_unique_articles_list, key=lambda x: x[1], reverse=True)
    
    print(f"\n[SYSTEM] Total unique recent articles to fetch full content for: {len(sorted_unique_articles)}")
    if sorted_unique_articles:
        for u, pd, t, hs, reg in sorted_unique_articles[:5]: # Print first 5 for brevity
             print(f"  - Example: {u} (Date: {pd.strftime('%Y-%m-%d')}, Title: {t[:50]}..., Region: {reg})")
    return sorted_unique_articles 

async def crawl_articles(articles_metadata):
    content_by_url = {} 
    if not articles_metadata:
        print("[SYSTEM] No recent articles to crawl for full content.")
        return content_by_url

    print("\n[ARTICLE CRAWLING] Starting to fetch full markdown for recent articles...")
    async with AsyncWebCrawler() as crawler:
        tasks = []
        for url, pub_date, title, snippet, region in articles_metadata: 
            print(f"  Queueing crawl for: {url} (Date: {pub_date.strftime('%Y-%m-%d')}, Title: {title[:30]}..., Region: {region})")
            tasks.append(crawler.arun(url=url)) 
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        print("\n[ARTICLE RESULTS] Processing results...")
        for i, res in enumerate(results):
            url, _, _, _, region = articles_metadata[i] 
            if isinstance(res, Exception):
                print(f"  ERROR crawling {url}: {res}")
            else:
                original_markdown = res.markdown if isinstance(res.markdown, str) else ""
                print(f"  SUCCESS crawling {url}. Original markdown length: {len(original_markdown)} characters.")
                
                related_article_urls = []
                if res.links:
                    for link_info in res.links.get("internal", []):
                        if link_info.get("href"):
                            related_article_urls.append(link_info["href"])
                    for link_info in res.links.get("external", []):
                        if link_info.get("href"):
                            related_article_urls.append(link_info["href"])
                related_article_urls = sorted(list(set(related_article_urls)))

                main_part_raw, sub_part_raw = split_main_and_subcontent(original_markdown)
                
                cleaned_main_part = main_part_raw
                cleaned_sub_part = sub_part_raw
                
                link_pattern = re.compile(r'\[([^\]]+)\]\(([^)]+)\)')
                related_set_for_cleaning = set(related_article_urls)

                def _strip_links(match):
                    text, url_ = match.group(1), match.group(2)
                    return text if url_ in related_set_for_cleaning else match.group(0)
                
                if main_part_raw: 
                    cleaned_main_part = link_pattern.sub(_strip_links, main_part_raw)
                
                if sub_part_raw:
                    cleaned_sub_part = link_pattern.sub(_strip_links, sub_part_raw)
                
                content_by_url[url] = {
                    "main_content": cleaned_main_part,
                    "subcontent": cleaned_sub_part,
                    "related_articles": related_article_urls,
                    "region": region
                }
                print(f"    Stored content for {url}. Main (cleaned): {len(cleaned_main_part)} chars, Sub (cleaned): {len(cleaned_sub_part)} chars, Links: {len(related_article_urls)}, Region: {region}")
    return content_by_url

async def main(google_api_key: str, cutoff_date: datetime):
    """
    Main function to orchestrate crawling, data extraction, and snippet generation.
    Now returns a list of article data instead of writing to JSON.
    """
    print(f"--- Starting This Week in Fintech Scraper (Target: {cutoff_date.strftime('%Y-%m-%d')}) ---")

    if not GEMINI_LIBRARY_AVAILABLE:
        print("ThisWeekInFintech: Gemini library not available. LLM tasks will be skipped.")

    # articles_metadata_from_index is list of (url, pub_date_obj, title, original_html_snippet, page_region_from_url)
    articles_metadata_from_index = await crawl_index_and_collect(cutoff_date)
    
    if not articles_metadata_from_index:
        print("ThisWeekInFintech: No new articles found from index pages within the cutoff date. Exiting.")
        return []

    articles_content_map = await crawl_articles(articles_metadata_from_index)

    output_articles_list = []
    if articles_metadata_from_index:
        print(f"\n[SYSTEM] Preparing {len(articles_metadata_from_index)} selected articles for output.")
        
        idx = 1 # Initialize index for article ID
        for item_url, pub_date_obj, item_title, original_html_snippet, _page_region_from_url in articles_metadata_from_index: # _page_region_from_url ignored
            article_content_data = articles_content_map.get(item_url)
            
            main_content_str = "Error: Content not found in map."
            # subcontent_str and related_links_list are derived from article_content_data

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
            coverage_area = "N/A" # This will be populated by LLM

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
                    coverage_area = categories.get("coverage_area", "N/A") # LLM determined coverage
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
            
            subcontent_str = article_content_data.get("subcontent", "") if article_content_data else ""
            related_links_list = article_content_data.get("related_articles", []) if article_content_data else []

            article_data_item = {
                "id": str(idx),
                "title": title_for_llm,
                "url": item_url,
                "snippet": llm_generated_snippet,
                "article_type": article_type,
                "coverage_area": coverage_area, # Use LLM-derived coverage_area
                "content": main_content_str, 
                # "subcontent": subcontent_str, # Decided to keep output simpler as per other scripts
                "source": "ThisWeekInFintech", 
                "published_at": pub_date_obj.isoformat() if pub_date_obj else None,
                "scraped_at": datetime.now(timezone.utc).isoformat(),
                "embedding": "", 
                "related_urls": json.dumps(related_links_list), 
                "title_embedding": "", 
                "snippet_embedding": "", 
                "content_embedding": "" 
            }
            output_articles_list.append(article_data_item)
            print(f"  Processed for output: {item_url} (ID: {idx}, Title: {title_for_llm[:30]}...)")
            idx += 1
    else:
         print("\n[SYSTEM] No articles identified from index pages. Output list will be empty.")

    print(f"--- This Week in Fintech Scraper Finished. Prepared {len(output_articles_list)} articles. ---")
    return output_articles_list
