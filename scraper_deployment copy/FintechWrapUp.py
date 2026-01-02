# Fintech Wrap Up News Scraper
# Fetch news from Sam Boboev's Substack blog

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
GEMINI_API_KEY_NEWS = os.getenv("GEMINI_API_KEY") # Ensure it's defined
gemini_api_key = GEMINI_API_KEY_NEWS # Define gemini_api_key for the script

INDEX_PAGES = [
    "https://www.fintechwrapup.com/archive?sort=new",
]
JSON_OUTPUT_FILE = "fintech_wrapup.json"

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
    Extracts article URLs, dates, titles, and HTML snippets from Fintech Wrap Up (Substack) HTML content.
    Returns list of tuples: (absolute_url, date_str, title, html_snippet)
    """
    matches = []
    print(f"[{current_index_page_url}] Reviewing HTML content with BeautifulSoup...")
    soup = BeautifulSoup(html_content, 'lxml')

    # Primary strategy: Find main container using the specific Fintech Wrap Up structure
    main_container = soup.select_one("#main > div:nth-child(2) > div")
    if not main_container:
        print(f"  [{current_index_page_url}] Could not find main container (#main > div:nth-child(2) > div)")
        return matches

    # Find the portable-archive-list within the main container
    archive_list = main_container.select_one("div.portable-archive-list")
    if not archive_list:
        print(f"  [{current_index_page_url}] Could not find portable-archive-list within main container")
        return matches

    # Find individual article elements (marked with role="article") within the portable-archive-list
    # This ensures we extract URL, title, and date from the same article source
    individual_articles = archive_list.select('div[role="article"]')
    
    # If no role="article" elements found, fall back to finding divs with both article links and time elements
    if not individual_articles:
        print(f"  [{current_index_page_url}] No role='article' elements found, using fallback strategy")
        all_divs = archive_list.select("div")
        individual_articles = []
        
        for div in all_divs:
            # Check if this div has both article links and time elements in the same scope
            article_links = div.select("a[href*='/p/']")
            time_elements = div.select("time[datetime]")
            
            # Only consider divs that have both links and times AND are relatively small (likely individual articles)
            if article_links and time_elements:
                # Check if this is likely an individual article (not a large container)
                # Individual articles typically have 1-3 article links and 1 time element
                if len(article_links) <= 3 and len(time_elements) <= 2:
                    individual_articles.append(div)
    
    # Remove duplicates based on article URLs
    unique_individual_articles = []
    seen_urls = set()
    
    for article in individual_articles:
        article_links = article.select("a[href*='/p/']")
        if not article_links:
            continue
            
        # Get the primary article URL from this article element
        primary_link = None
        for link in article_links:
            href = link.get('href', '').strip()
            if href:
                # Convert to absolute URL
                if not href.startswith(('http://', 'https://')):
                    parsed_base = urlparse(current_index_page_url)
                    effective_base_for_join = f"{parsed_base.scheme}://{parsed_base.netloc}"
                    href = urljoin(effective_base_for_join, href)
                
                # Use the first substantial link as primary
                link_text = link.get_text(strip=True)
                if len(link_text) > 10 and href not in seen_urls:
                    primary_link = link
                    seen_urls.add(href)
                    break
        
        if primary_link:
            unique_individual_articles.append(article)
    
    if not unique_individual_articles:
        print(f"  [{current_index_page_url}] No individual article elements found")
        return matches

    print(f"  [{current_index_page_url}] Found {len(unique_individual_articles)} individual article elements")

    for article_num, article_element in enumerate(unique_individual_articles, 1):
        article_url = None
        date_str = None
        title_text = "N/A"
        html_snippet_text = "N/A"
        
        # Extract information from this individual article element
        # All data (URL, title, date) should come from the same article element
        
        # Extract article URL and title from the primary article link within this element
        article_links = article_element.select("a[href*='/p/']")
        primary_link = None
        
        # Find the most likely title link (usually the longest text or first substantial link)
        for link in article_links:
            link_text = link.get_text(strip=True)
            if link_text and len(link_text) > 10:  # Reasonable title length
                if not primary_link or len(link_text) > len(primary_link.get_text(strip=True)):
                    primary_link = link
        
        if primary_link:
            # Extract URL
            raw_url = primary_link.get('href', '').strip()
            if raw_url:
                if not raw_url.startswith(('http://', 'https://')):
                    parsed_base = urlparse(current_index_page_url)
                    effective_base_for_join = f"{parsed_base.scheme}://{parsed_base.netloc}"
                    article_url = urljoin(effective_base_for_join, raw_url)
                else:
                    article_url = raw_url
            
            # Extract title
            title_text = primary_link.get_text(strip=True)
            
            # Use title as initial snippet
            html_snippet_text = title_text

        # Extract date from time element within THIS SAME article element
        time_element = article_element.select_one("time[datetime]")
        if time_element:
            date_str = time_element.get('datetime', '').strip()

        # Try to find a better snippet (look for additional descriptive text within this article)
        all_links = article_element.select("a")
        for link in all_links:
            link_text = link.get_text(strip=True)
            # Look for text that's different from title and longer (likely description)
            if (link_text and len(link_text) > 20 and 
                link_text != title_text and 
                link.get('href', '').strip() == article_url):
                html_snippet_text = link_text
                break
        
        # Fallback: try to find any descriptive text in this article element
        if html_snippet_text == title_text:
            all_text_elements = article_element.select("a, p, div")
            for elem in all_text_elements:
                elem_text = elem.get_text(strip=True)
                if (elem_text and len(elem_text) > 30 and 
                    elem_text != title_text and 
                    not elem_text.startswith(('http', 'www'))):
                    html_snippet_text = elem_text[:200] + "..." if len(elem_text) > 200 else elem_text
                    break

        # Validate we have the minimum required information
        if article_url and title_text and title_text != "N/A":
            # If we don't have a date, that's not ideal but we'll still process it
            if not date_str:
                print(f"    Article {article_num}: WARNING - No date found, using current date")
                date_str = datetime.now(timezone.utc).isoformat()
            
            # Ensure we have a reasonable snippet
            if not html_snippet_text or html_snippet_text == "N/A" or len(html_snippet_text.strip()) < 5:
                html_snippet_text = title_text if title_text else "Snippet N/A"
            
            matches.append((article_url, date_str, title_text, html_snippet_text))
            print(f"    Article {article_num}: SUCCESS - URL={article_url}, Title='{title_text[:30]}...', Date={date_str[:19]}")
        else:
            print(f"    Article {article_num}: FAILED - URL='{article_url}', Title='{title_text}'")

    # Fallback strategy if primary method fails
    if not matches:
        print(f"  [{current_index_page_url}] Primary method failed, trying broader fallback...")
        
        # Try to find individual article elements with role="article" anywhere on the page
        fallback_articles = soup.select('div[role="article"]')
        
        # If still no luck, try finding smaller divs that have both article links and time elements
        if not fallback_articles:
            print(f"  [{current_index_page_url}] No role='article' elements found in fallback, trying div-based approach...")
            all_divs = soup.select("div")
            
            for div in all_divs:
                article_links = div.select("a[href*='/p/']")
                time_elements = div.select("time[datetime]")
                
                # Look for smaller containers likely to be individual articles
                if (article_links and time_elements and 
                    len(article_links) <= 3 and len(time_elements) <= 2):
                    fallback_articles.append(div)
        
        processed_urls = set()
        
        for article_elem in fallback_articles:
            # Extract from this individual article element
            article_links = article_elem.select("a[href*='/p/']")
            if not article_links:
                continue
                
            # Get primary link
            primary_link = None
            for link in article_links:
                link_text = link.get_text(strip=True)
                if link_text and len(link_text) > 10:
                    primary_link = link
                    break
            
            if not primary_link:
                continue
                
            raw_url = primary_link.get('href', '').strip()
            if not raw_url or raw_url in processed_urls:
                continue
                
            # Get time element from the same article element
            time_elem = article_elem.select_one("time[datetime]")
            if not time_elem:
                continue
                
            # Process URL
            if not raw_url.startswith(('http://', 'https://')):
                parsed_base = urlparse(current_index_page_url)
                effective_base_for_join = f"{parsed_base.scheme}://{parsed_base.netloc}"
                article_url = urljoin(effective_base_for_join, raw_url)
            else:
                article_url = raw_url
            
            # Get title and date from the same article element   
            title = primary_link.get_text(strip=True)
            date_str = time_elem.get('datetime', '').strip()
            
            if article_url and title and date_str and len(title) > 10:
                processed_urls.add(raw_url)
                matches.append((article_url, date_str, title, title))
                print(f"    FALLBACK: Found article - {title[:30]}...")

    if not matches:
        print(f"  [{current_index_page_url}] No articles found with any method")
    else:
        print(f"  [{current_index_page_url}] Successfully extracted {len(matches)} articles")
    
    return matches

def parse_date_from_datetime_attr(date_str: str) -> datetime:
    """Parses YYYY-MM-DDTHH:mm:ss.sssZ date string."""
    try:
        dt_str_to_parse = date_str
        if dt_str_to_parse.endswith('Z'):
            dt_str_to_parse = dt_str_to_parse[:-1] + "+00:00"
        
        if 'T' not in dt_str_to_parse and len(dt_str_to_parse) == 10: 
            dt_obj = datetime.strptime(dt_str_to_parse, "%Y-%m-%d")
            return dt_obj.replace(tzinfo=timezone.utc) 

        try:
            dt_obj = datetime.fromisoformat(dt_str_to_parse)
            if dt_obj.tzinfo is None or dt_obj.tzinfo.utcoffset(dt_obj) is None:
                return dt_obj.replace(tzinfo=timezone.utc)
            return dt_obj 
        except ValueError:
            for fmt in ("%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
                try:
                    # Handle cases where timezone might be missing or strptime doesn't like full tz str with %z
                    temp_dt_str = dt_str_to_parse
                    tz_part = ""
                    if '%z' in fmt:
                        if '+' in temp_dt_str[10:]:
                            parts = temp_dt_str.split('+')
                            temp_dt_str = parts[0]
                            tz_part = "+" + parts[1]
                        elif '-' in temp_dt_str[10:]:
                            parts = temp_dt_str.split('-')
                            temp_dt_str = parts[0]
                            tz_part = "-" + parts[1]
                    
                    # remove microseconds if format does not expect it, or if it's too long for strptime
                    if '.' in temp_dt_str and '%f' not in fmt:
                        temp_dt_str = temp_dt_str.split('.')[0]
                    elif '.' in temp_dt_str and '%f' in fmt and len(temp_dt_str.split('.')[1].split('+')[0].split('-')[0]) > 6:
                        main_part, micro_part = temp_dt_str.split('.')
                        micro_part_actual = micro_part.split('+')[0].split('-')[0][:6]
                        temp_dt_str = f"{main_part}.{micro_part_actual}{tz_part}"
                    else:
                        temp_dt_str += tz_part

                    dt_obj = datetime.strptime(temp_dt_str, fmt.replace('%z',''))
                    
                    if dt_obj.tzinfo is None or dt_obj.tzinfo.utcoffset(dt_obj) is None:
                         return dt_obj.replace(tzinfo=timezone.utc)
                    return dt_obj 
                except ValueError:
                    continue 
            raise ValueError(f"Could not parse date: {date_str} with fromisoformat or common strptime formats.")

    except ValueError as e:
        print(f"    [DATE_PARSE_ERROR] Initial error for date: {date_str}. Error: {e}. Trying final simpler formats.")
        try: 
            return datetime.strptime(date_str.split('T')[0], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            raise ValueError(f"Unable to parse date string: {date_str} with any known format after all fallbacks.")

# ---- main ------------------------------------------------------------------
async def crawl_index_and_collect(cutoff_date: datetime):
    # Using a map for deduplication: url -> (published_datetime, title, original_html_snippet)
    unique_articles_metadata_map = {} 
    # cutoff = datetime.now(timezone.utc) - timedelta(days=60) # Cutoff date is now passed in
    print(f"[SYSTEM] Cutoff date: {cutoff_date.strftime('%Y-%m-%d %H:%M:%S %Z')} (articles NEWER than this will be included)")

    async with AsyncWebCrawler() as crawler:
        for idx_url in INDEX_PAGES:
            print(f"\n[INDEX PROCESSING] Starting for: {idx_url}")
            try:
                result = await crawler.arun(url=idx_url)
                if not result or not result.html:
                    print(f"  [{idx_url}] Failed to fetch or empty HTML content.")
                    continue
                print(f"  [{idx_url}] Successfully fetched. HTML length: {len(result.html)} chars.")
                
                extracted_details_from_page = extract_article_details_from_html_bs(result.html, idx_url, idx_url)

                print(f"  [{idx_url}] Filtering {len(extracted_details_from_page)} extracted articles from page...")
                for url, date_str_from_attr, title, html_snippet in extracted_details_from_page:
                    try:
                        published_dt = parse_date_from_datetime_attr(date_str_from_attr)
                        # print(f"    [{idx_url}] Candidate: URL='{url}', Date(attr)='{date_str_from_attr}', Parsed='{published_dt.strftime('%Y-%m-%d %Z')}', Title='{title[:30]}...'") # Verbose
                        
                        if published_dt >= cutoff_date:
                            if url not in unique_articles_metadata_map:
                                unique_articles_metadata_map[url] = (published_dt, title, html_snippet)
                                print(f"      ADDED (WITHIN CUTOFF & NEW): URL='{url}', Date='{published_dt.strftime('%Y-%m-%d')}', Title='{title[:30]}...'")
                            else: 
                                print(f"      IGNORED (WITHIN CUTOFF BUT DUPLICATE URL): URL='{url}', Title='{title[:30]}...'")
                        else:
                            print(f"      DISCARDED (TOO OLD): URL='{url}', Date='{published_dt.strftime('%Y-%m-%d')}', Title='{title[:30]}...'")
                    except ValueError as e:
                        print(f"    ERROR processing article data (date parse likely): URL='{url}', DateStr='{date_str_from_attr}'. Error: {e}")
                        continue 
            except Exception as e:
                print(f"  [{idx_url}] CRITICAL ERROR processing index page: {e}")
                continue 
    
    final_unique_articles_list = []
    for url_key, (pub_dt_val, title_val, html_snip_val) in unique_articles_metadata_map.items():
        final_unique_articles_list.append((url_key, pub_dt_val, title_val, html_snip_val))
    
    sorted_unique_articles = sorted(final_unique_articles_list, key=lambda x: x[1], reverse=True)
    
    print(f"\n[SYSTEM] Total unique recent articles to fetch full content for: {len(sorted_unique_articles)}")
    if sorted_unique_articles:
        for u, pd, t, hs in sorted_unique_articles[:5]: # Print first 5 for brevity
             print(f"  - Example: {u} (Date: {pd.strftime('%Y-%m-%d')}, Title: {t[:50]}...)")
    return sorted_unique_articles

async def crawl_articles(articles_metadata):
    content_by_url = {} 
    if not articles_metadata:
        print("[SYSTEM] No recent articles to crawl for full content.")
        return content_by_url

    print("\n[ARTICLE CRAWLING] Starting to fetch full markdown for recent articles...")
    async with AsyncWebCrawler() as crawler:
        tasks = []
        for url, pub_date, title, _original_snippet in articles_metadata:
            # print(f"  Queueing crawl for: {url} (Date: {pub_date.strftime('%Y-%m-%d')}, Title: {title[:30]}...)") # Verbose
            tasks.append(crawler.arun(url=url)) 
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        print("\n[ARTICLE RESULTS] Processing crawled article results...")
        for i, res in enumerate(results):
            url, _, current_title, _ = articles_metadata[i] 
            if isinstance(res, Exception):
                print(f"  ERROR crawling {url} (Title: {current_title[:30]}...): {res}")
                content_by_url[url] = { # Ensure an entry exists even on error for main loop
                    "main_content": f"Error: Crawling failed for this article. Details: {str(res)}",
                    "subcontent": "", "related_articles": []}
            elif not res or not res.markdown:
                print(f"  WARNING: No markdown content returned for {url} (Title: {current_title[:30]}...). Might be paywalled or error.")
                content_by_url[url] = {
                    "main_content": "Error: Content not retrieved or empty.",
                    "subcontent": "", "related_articles": []}
            else:
                original_markdown = res.markdown if isinstance(res.markdown, str) else ""
                # print(f"  SUCCESS crawling {url} (Title: {current_title[:30]}...). Markdown length: {len(original_markdown)} chars.") # Verbose
                
                related_article_urls = []
                if res.links: 
                    for link_info in res.links.get("internal", []):
                        if link_info.get("href"): related_article_urls.append(link_info["href"])
                    for link_info in res.links.get("external", []):
                        if link_info.get("href"): related_article_urls.append(link_info["href"])
                related_article_urls = sorted(list(set(related_article_urls)))

                main_part_raw, sub_part_raw = split_main_and_subcontent(original_markdown)
                
                cleaned_main_part = main_part_raw 
                cleaned_sub_part = sub_part_raw
                # link_pattern = re.compile(r'\[([^\]]+)\]\(([^)]+)\)') # Example, not used

                content_by_url[url] = {
                    "main_content": cleaned_main_part,
                    "subcontent": cleaned_sub_part, 
                    "related_articles": related_article_urls
                }
                # print(f"    Stored content for {url}. Main: {len(cleaned_main_part)} chars, Sub: {len(cleaned_sub_part)} chars, Links: {len(related_article_urls)}") # Verbose
    return content_by_url

async def main(google_api_key: str, cutoff_date: datetime):
    """
    Main function to orchestrate crawling, data extraction, and snippet generation.
    Returns a list of article data dictionaries.
    """
    print(f"--- Starting Fintech Wrap Up Scraper (Target: {cutoff_date.strftime('%Y-%m-%d')}) ---")

    if not GEMINI_LIBRARY_AVAILABLE:
        print("FintechWrapUp: Gemini library not available. LLM tasks will be skipped.")

    articles_metadata_from_index = await crawl_index_and_collect(cutoff_date)
    
    if not articles_metadata_from_index:
        print("FintechWrapUp: No new articles found from index pages within the cutoff date. Exiting.")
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
                "source": "FintechWrapUp", 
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

    print(f"--- Fintech Wrap Up Scraper Finished. Prepared {len(output_articles_list)} articles. ---")
    return output_articles_list

if __name__ == "__main__":
    if not gemini_api_key:
        print("ERROR: GEMINI_API_KEY is not set. Please ensure it's defined in your .env file.")
        exit(1)
    
    async def run_fintech_wrapup_scraper():
        cutoff = datetime.now(timezone.utc) - timedelta(days=7)
        print(f"Running Fintech Wrap Up scraper with cutoff date: {cutoff.strftime('%Y-%m-%d %H:%M:%S %Z')}")
        
        scraped_data = await main(google_api_key=gemini_api_key, cutoff_date=cutoff)
        
        if scraped_data:
            # Save to JSON file
            with open(JSON_OUTPUT_FILE, 'w', encoding='utf-8') as f:
                json.dump({"articles": scraped_data}, f, ensure_ascii=False, indent=4)
            
            print(f"Successfully scraped {len(scraped_data)} articles and saved to {JSON_OUTPUT_FILE}")
            for i, article in enumerate(scraped_data, 1):
                print(f"{i}. {article.get('title', 'N/A')[:60]}... ({article.get('published_at', 'N/A')[:10]})")
        else:
            print("No articles retrieved within the cutoff period.")

    asyncio.run(run_fintech_wrapup_scraper())