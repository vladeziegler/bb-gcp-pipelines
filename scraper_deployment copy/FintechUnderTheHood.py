# Fintech Under The Hood News Scraper
# Fetch news from Jas Shah's Substack blog

import re
import asyncio
import json

from datetime import datetime, timedelta, timezone
from bs4 import BeautifulSoup
from urllib.parse import urljoin, urlparse


from crawl4ai import AsyncWebCrawler

# Import the centralized snippet generator
from snippetGenerator import generate_gemini_snippet, categorize_article_with_gemini, GEMINI_LIBRARY_AVAILABLE
import os
import dotenv # Added for consistency
dotenv.load_dotenv() # Added for consistency
GEMINI_API_KEY_NEWS = os.getenv("GEMINI_API_KEY")
gemini_api_key = GEMINI_API_KEY_NEWS # Define gemini_api_key for the script

# GOOGLE_API_KEY will be passed to main()

# try:
#     import google.generativeai as genai
#     GEMINI_LIBRARY_AVAILABLE = True
# except ImportError:
#     GEMINI_LIBRARY_AVAILABLE = False
#     print("Google Generative AI library not available. Install with: pip install google-generativeai")

INDEX_PAGES = [
    "https://jasshah.substack.com/t/under-the-hood",
    "https://jasshah.substack.com/t/product-development",
    "https://jasshah.substack.com/t/fintechs",
    "https://jasshah.substack.com/t/open-banking"
]
JSON_OUTPUT_FILE = "fintech_under_the_hood.json"

# ---- helpers ---------------------------------------------------------------

def split_main_and_subcontent(original_markdown: str) -> tuple[str, str]:
    if not original_markdown or not isinstance(original_markdown, str):
        print("    [SPLIT_CONTENT] Input markdown is empty or not a string.")
        return "", ""
    # For Substack, the main content is usually clearly demarcated.
    # However, without specific universal markers for subcontent across all articles,
    # we'll start by putting everything into main_content.
    # This can be refined if consistent patterns for "further reading" or similar sections emerge.
    print(f"    [SPLIT_CONTENT] Moving all content to main_content. Length: {len(original_markdown)} characters.")
    return original_markdown.strip(), ""

def extract_article_details_from_html_bs(html_content: str, base_url: str, current_index_page_url: str):
    """
    Extracts article URLs, dates, titles, and HTML snippets from Fintech Under The Hood (Substack) HTML content.
    Returns list of tuples: (absolute_url, date_str, title, html_snippet)
    """
    matches = []
    print(f"[{current_index_page_url}] Reviewing HTML content with BeautifulSoup...")
    soup = BeautifulSoup(html_content, 'lxml')

    # Substack structure: articles are often within a list.
    # Based on user-provided JS paths, a common parent might be 'div.portable-archive-list'.
    # Each item within that list could be a 'div' or an 'article' tag.
    # Let's try to find 'div.portable-archive-list' and then its direct children.
    
    article_list_container = soup.select_one("div.portable-archive-list")
    if article_list_container:
        # Direct children 'div's of the portable-archive-list seem to be the article containers
        article_cards = article_list_container.find_all('div', recursive=False)
        # Sometimes substack might wrap these further, let's add a fallback for divs that contain a 'time' tag and an 'a' tag with 'href'
        if not article_cards:
             article_cards = article_list_container.select('div:has(time[datetime]):has(a[href])')
    else:
        # Broader fallback if 'portable-archive-list' is not found
        print(f"  [{current_index_page_url}] 'div.portable-archive-list' not found, trying broader selectors for article cards...")
        # Substack often uses 'article' tags as well, or divs that directly contain typical article elements.
        article_cards = soup.select('article.post-preview, div.post-preview, div.pencraft > div > div[role="article"]')
        if not article_cards:
            # A very general fallback based on common substack structures if specific ones fail
            article_cards = soup.select('div[class*="portable-archive-list__item"], div[class*="post-card"]')

    print(f"  [{current_index_page_url}] Found {len(article_cards)} potential article cards with chosen selector.")

    if not article_cards:
        print(f"  [{current_index_page_url}] No article cards found with attempted selectors. Trying to parse the whole page for links and dates.")
        # If no distinct cards, try to find all links and time elements on the page as a last resort.
        # This is less precise and might require more filtering later.
        all_links = soup.find_all('a', href=True)
        all_times = soup.find_all('time', attrs={'datetime': True})
        
        # Crude pairing attempt (highly experimental)
        temp_matches = {}
        for link_tag in all_links:
            href = link_tag.get('href')
            text = link_tag.get_text(strip=True)
            if href and text and href.startswith('/p/'): # Substack article links often start with /p/
                # Try to find a nearby time tag or the first available one
                time_tag = link_tag.find_previous('time', attrs={'datetime': True}) or \
                           link_tag.find_next('time', attrs={'datetime': True}) or \
                           (all_times[0] if all_times else None)
                
                if time_tag and time_tag.get('datetime'):
                    date_str_val = time_tag['datetime'].strip()
                    abs_url = urljoin(base_url, href.strip())
                    if abs_url not in temp_matches: # Avoid duplicate URLs from this crude method
                         temp_matches[abs_url] = (date_str_val, text, text) # title and snippet are the same here

        for abs_url_key, (date_val, title_val, snip_val) in temp_matches.items():
            matches.append((abs_url_key, date_val, title_val, snip_val))
        if matches:
            print(f"  [{current_index_page_url}] Fallback: Found {len(matches)} potential articles by parsing all links/times.")
        else:
            print(f"  [{current_index_page_url}] Fallback: No articles found even with broad link/time parsing.")
        return matches


    for i, card in enumerate(article_cards):
        article_url = None
        date_str = None
        title_text = "N/A"
        html_snippet_text = "N/A"

        # Title and URL extraction:
        # User indicated snippet/title is in: <a href="..." class="... clamp-y7pNm8 clamp-2-kM02pu ...">
        # Let's look for an <a> tag with 'clamp-y7pNm8' or 'clamp-2-kM02pu' or similar 'clamp' classes,
        # or more generally, a prominent link within the card.
        
        # Most substack article links are within a div that might have a title and then a snippet link.
        # The main title/link might be an <h2><a>...</a></h2> or similar structure.
        # Or a direct <a> tag with prominent text.

        # Attempt 1: Look for specific <a> tag classes provided by user for snippet/title
        title_link_tag = card.select_one('a.clamp-y7pNm8, a.clamp-2-kM02pu, a[class*="clamp-"]')
        
        if not title_link_tag:
            # Attempt 2: Look for a link within a heading (h2, h3)
            heading_with_link = card.select_one('h2 > a[href], h3 > a[href]')
            if heading_with_link:
                title_link_tag = heading_with_link
            else:
                # Attempt 3: Find the most prominent link in the card (e.g., first one with /p/ in href)
                potential_links = card.find_all('a', href=True)
                for pl_tag in potential_links:
                    if '/p/' in pl_tag.get('href', ''): # Substack post URLs usually contain /p/
                        title_link_tag = pl_tag
                        break
                if not title_link_tag and potential_links: # Fallback to first link if no /p/ found
                    title_link_tag = potential_links[0]

        if title_link_tag and title_link_tag.get('href'):
            raw_url = title_link_tag['href'].strip()
            if not raw_url.startswith(('http://', 'https://')):
                article_url = urljoin(base_url, raw_url)
            else:
                article_url = raw_url
            
            title_text = title_link_tag.get_text(strip=True)
            html_snippet_text = title_text # As per user, title link text is also the snippet

            # If title_text is short or placeholder-like, try to find a more descriptive title from a heading
            if len(title_text) < 20 or "untitled" in title_text.lower():
                h_tag = card.find(['h1', 'h2', 'h3', 'h4'])
                if h_tag and h_tag.get_text(strip=True):
                    # Check if this h_tag is different from the link text and more substantial
                    h_text = h_tag.get_text(strip=True)
                    if h_text != title_text and len(h_text) > len(title_text):
                        title_text = h_text # Prefer heading text if more substantial
        else:
            print(f"  [{current_index_page_url}] Card {i+1}: Could not find a suitable title/link tag. Card HTML: {str(card)[:200]}...")
            # continue # If no title link, card is likely not an article item

        # Date extraction:
        # User indicated: <time datetime="..." class="date-rtYe1v">
        time_tag = card.find('time', class_="date-rtYe1v", attrs={'datetime': True})
        if not time_tag: # Fallback to any time tag with datetime if specific class fails
            time_tag = card.find('time', attrs={'datetime': True})
            
        if time_tag:
            date_str = time_tag['datetime'].strip()
        else:
            # If time_tag is still not found with article_url, maybe it's outside this specific card structure
            # Try to find any time tag within the broader document if this card seems valid otherwise
            if article_url:
                page_time_tag = soup.find('time', class_="date-rtYe1v", attrs={'datetime': True}) or soup.find('time', attrs={'datetime': True})
                if page_time_tag:
                    # This is a rough association, assuming a general date for items if not card-specific
                    # date_str = page_time_tag['datetime'].strip()
                    print(f"  [{current_index_page_url}] Card {i+1}: No specific date found in card. Consider page-level date (not used for this item).")


        # If we have an article_url and a date, consider it a match. Title might be improved later.
        if article_url and date_str:
            if not title_text or title_text == "N/A" or len(title_text) < 5 : # If title is still poor
                # Fallback: try to get any h2/h3 from the card as title
                header_in_card = card.find(['h2', 'h3'])
                if header_in_card:
                    title_text = header_in_card.get_text(strip=True)
                else: # Or any link text if still no title
                    any_link_in_card = card.find('a', href=True)
                    if any_link_in_card:
                         title_text = any_link_in_card.get_text(strip=True)
                if not title_text : title_text = "Title N/A - Check Extraction" # Final fallback

            if not html_snippet_text or html_snippet_text == "N/A" or len(html_snippet_text) < 10:
                # If initial snippet (from title link) is poor, try to find a <p> tag as snippet
                p_tag_snippet = card.find('p')
                if p_tag_snippet and len(p_tag_snippet.get_text(strip=True)) > 10:
                    html_snippet_text = p_tag_snippet.get_text(strip=True)
                elif title_text and title_text != "Title N/A - Check Extraction": # Fallback snippet to title if p fails
                    html_snippet_text = title_text
                else:
                    html_snippet_text = "Snippet N/A"


            matches.append((article_url, date_str, title_text, html_snippet_text))
            print(f"  [{current_index_page_url}] Extracted: URL='{article_url}', Date='{date_str}', Title='{title_text[:50]}...', Snippet='{html_snippet_text[:70]}...'")
        else:
            print(f"  [{current_index_page_url}] Incomplete extraction for card {i+1}: URL={article_url}, Date={date_str}, Title='{title_text[:50]}...'. Card HTML: {str(card)[:200]}...")
            if not article_url: print(f"    Missing URL for card {i+1}")
            if not date_str: print(f"    Missing Date for card {i+1}")
            # No need to print missing title here as it can be derived

    if not matches:
        print(f"  [{current_index_page_url}] No complete article details (URL, date, title) extracted after refined logic for this page.")
    return matches

def parse_date_from_datetime_attr(date_str: str) -> datetime:
    """Parses YYYY-MM-DDTHH:mm:ss.sssZ date string."""
    try:
        # Handle potential 'Z' for UTC and milliseconds
        dt_str_to_parse = date_str
        if dt_str_to_parse.endswith('Z'):
            dt_str_to_parse = dt_str_to_parse[:-1] + "+00:00"
        
        # datetime.fromisoformat handles strings with or without milliseconds, and with timezone offsets
        # Ensure there's a timezone part for fromisoformat if 'Z' wasn't originally there.
        # If there's no 'T', it might be just YYYY-MM-DD
        if 'T' not in dt_str_to_parse and len(dt_str_to_parse) == 10: # YYYY-MM-DD
            dt_obj = datetime.strptime(dt_str_to_parse, "%Y-%m-%d")
            return dt_obj.replace(tzinfo=timezone.utc) # Assume UTC

        # Check if timezone info is missing after stripping Z and no offset was present
        # A bit of a simplification: if it doesn't end with an offset like +XX:XX or -XX:XX
        if not (dt_str_to_parse[-6] in ['+', '-'] and dt_str_to_parse[-3] == ':'):
            # If it was like "YYYY-MM-DDTHH:MM:SS" (no Z, no offset, no millis)
            # We need to add UTC assumption if fromisoformat is to work reliably without it
            try:
                # Try parsing first to see if it's already in a full iso format python understands
                temp_dt = datetime.fromisoformat(dt_str_to_parse)
                if temp_dt.tzinfo is None or temp_dt.tzinfo.utcoffset(temp_dt) is None:
                    # If tzinfo is naive, make it UTC
                    return temp_dt.replace(tzinfo=timezone.utc)
                return temp_dt # Already timezone-aware
            except ValueError:
                 # If fromisoformat fails, it might be missing tz, so try strptime and add utc
                 try:
                    dt_obj = datetime.strptime(dt_str_to_parse, "%Y-%m-%dT%H:%M:%S")
                    return dt_obj.replace(tzinfo=timezone.utc)
                 except ValueError:
                    # Try without seconds if previous failed
                    dt_obj = datetime.strptime(dt_str_to_parse, "%Y-%m-%dT%H:%M")
                    return dt_obj.replace(tzinfo=timezone.utc)

        return datetime.fromisoformat(dt_str_to_parse)

    except ValueError as e:
        print(f"    [DATE_PARSE_ERROR] Initial error for date: {date_str}. Error: {e}. Trying final simpler formats.")
        # Fallback for YYYY-MM-DD if full ISO parse fails
        try:
            return datetime.strptime(date_str.split('T')[0], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            raise ValueError(f"Unable to parse date string: {date_str} with any known format after all fallbacks.")

# ---- main ------------------------------------------------------------------
async def crawl_index_and_collect(cutoff_date: datetime):
    # Using a map for deduplication: url -> (published_datetime, title, original_html_snippet)
    unique_articles_metadata_map = {} 
    # cutoff = datetime.now(timezone.utc) - timedelta(days=60) # Cutoff date is now passed in
    print(f"[SYSTEM] Cutoff date for recent articles: {cutoff_date.strftime('%Y-%m-%d %H:%M:%S %Z')}")

    # Substack base URLs can be inferred if needed, but INDEX_PAGES are full URLs
    # base_domain_for_joins = urlparse(INDEX_PAGES[0]).scheme + "://" + urlparse(INDEX_PAGES[0]).netloc if INDEX_PAGES else ""

    async with AsyncWebCrawler() as crawler:
        for idx_url in INDEX_PAGES:
            print(f"\n[INDEX PROCESSING] Starting for: {idx_url}")
            try:
                result = await crawler.arun(url=idx_url)
                if not result or not result.html:
                    print(f"  [{idx_url}] Failed to fetch or empty HTML content.")
                    continue
                print(f"  [{idx_url}] Successfully fetched. HTML length: {len(result.html)} chars.")
                
                # base_url for urljoin should be the current index page URL itself to resolve relative links correctly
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
                            else: # Article already seen, potentially from another category page
                                print(f"      [{idx_url}] IGNORED (RECENT BUT URL ALREADY SEEN): URL='{url}', Title='{title[:30]}...'")
                        else:
                            print(f"      [{idx_url}] DISCARDED (OLD): URL='{url}', Date='{published_dt.strftime('%Y-%m-%d')}', Title='{title[:30]}...'")
                    except ValueError as e:
                        print(f"    [{idx_url}] ERROR processing article data for URL='{url}', DateStr='{date_str_from_attr}'. Error: {e}")
                        continue # Skip to next article detail
            except Exception as e:
                print(f"  [{idx_url}] ERROR processing index page: {e}")
                continue # Skip to next index page
    
    # Convert map to list for sorting
    final_unique_articles_list = []
    for url_key, (pub_dt_val, title_val, html_snip_val) in unique_articles_metadata_map.items():
        final_unique_articles_list.append((url_key, pub_dt_val, title_val, html_snip_val))
    
    # Sort by publication date, newest first
    sorted_unique_articles = sorted(final_unique_articles_list, key=lambda x: x[1], reverse=True)
    
    print(f"\n[SYSTEM] Total unique recent articles to fetch full content for: {len(sorted_unique_articles)}")
    for u, pd, t, hs in sorted_unique_articles:
        print(f"  - URL: {u} (Date: {pd.strftime('%Y-%m-%d')}, Title: {t[:50]}..., HTML Snippet: {hs[:50]}...)")
    return sorted_unique_articles # List of (url, datetime_object, title, original_html_snippet)

async def crawl_articles(articles_metadata):
    content_by_url = {} 
    if not articles_metadata:
        print("[SYSTEM] No recent articles to crawl for full content.")
        return content_by_url

    print("\n[ARTICLE CRAWLING] Starting to fetch full markdown for recent articles...")
    async with AsyncWebCrawler() as crawler:
        tasks = []
        for url, pub_date, title, _original_snippet in articles_metadata: # original_snippet not needed here
            print(f"  Queueing crawl for: {url} (Date: {pub_date.strftime('%Y-%m-%d')}, Title: {title[:30]}...)")
            tasks.append(crawler.arun(url=url)) # arun is the async version
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        print("\n[ARTICLE RESULTS] Processing crawled article results...")
        for i, res in enumerate(results):
            url, _, current_title, _ = articles_metadata[i] # Get corresponding URL and title
            if isinstance(res, Exception):
                print(f"  ERROR crawling {url} (Title: {current_title[:30]}...): {res}")
            elif not res or not res.markdown:
                print(f"  WARNING: No markdown content returned for {url} (Title: {current_title[:30]}...). Might be paywalled or error.")
                content_by_url[url] = {
                    "main_content": "Error: Content not retrieved or empty.",
                    "subcontent": "",
                    "related_articles": []
                }
            else:
                original_markdown = res.markdown if isinstance(res.markdown, str) else ""
                print(f"  SUCCESS crawling {url} (Title: {current_title[:30]}...). Markdown length: {len(original_markdown)} chars.")
                
                related_article_urls = []
                if res.links: # crawl4ai provides links in a structured way
                    for link_info in res.links.get("internal", []):
                        if link_info.get("href"): related_article_urls.append(link_info["href"])
                    for link_info in res.links.get("external", []):
                        if link_info.get("href"): related_article_urls.append(link_info["href"])
                related_article_urls = sorted(list(set(related_article_urls))) # Deduplicate and sort

                main_part_raw, sub_part_raw = split_main_and_subcontent(original_markdown)
                
                # Simple link stripping example (can be enhanced or removed)
                # This currently doesn't differentiate between related article links and other links.
                cleaned_main_part = main_part_raw 
                cleaned_sub_part = sub_part_raw
                # Basic regex to find markdown links: [text](url)
                link_pattern = re.compile(r'\[([^\]]+)\]\(([^)]+)\)')
                
                # Example: if you want to remove *all* links from content (usually not desired)
                # cleaned_main_part = link_pattern.sub(r'\1', main_part_raw) # Replaces [text](url) with just 'text'
                # cleaned_sub_part = link_pattern.sub(r'\1', sub_part_raw)

                content_by_url[url] = {
                    "main_content": cleaned_main_part,
                    "subcontent": cleaned_sub_part, # Will be empty based on current split_main_and_subcontent
                    "related_articles": related_article_urls
                }
                print(f"    Stored content for {url}. Main (cleaned): {len(cleaned_main_part)} chars, Sub (cleaned): {len(cleaned_sub_part)} chars, Links: {len(related_article_urls)}")
    return content_by_url

async def main(google_api_key: str, cutoff_date: datetime):
    """
    Main function to orchestrate crawling, data extraction, and snippet generation.
    Returns a list of article data dictionaries.
    """
    print(f"--- Starting Fintech Under The Hood Scraper (Target: {cutoff_date.strftime('%Y-%m-%d')}) ---")

    if not GEMINI_LIBRARY_AVAILABLE:
        print("FintechUnderTheHood: Gemini library not available. LLM tasks will be skipped.")

    articles_metadata_from_index = await crawl_index_and_collect(cutoff_date)
    
    if not articles_metadata_from_index:
        print("FintechUnderTheHood: No new articles found from index pages within the cutoff date. Exiting.")
        return []

    articles_content_map = await crawl_articles(articles_metadata_from_index)

    output_articles_list = []
    if articles_metadata_from_index:
        print(f"\n[SYSTEM] Preparing {len(articles_metadata_from_index)} selected articles for output.")
        
        idx = 1 # Initialize index for article ID
        # articles_metadata_from_index contains tuples of: (item_url, pub_date_obj, item_title, original_html_snippet)
        for item_url, pub_date_obj, item_title, original_html_snippet in articles_metadata_from_index:
            article_content_data = articles_content_map.get(item_url)
            
            main_content_str = "Error: Content not found in map."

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
                "source": "FintechUnderTheHood", 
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

    print(f"--- Fintech Under The Hood Scraper Finished. Prepared {len(output_articles_list)} articles. ---")
    return output_articles_list