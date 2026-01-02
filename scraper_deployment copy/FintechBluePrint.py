# Fintech Blueprint News Scraper
# Fetch news from Lex Sokolin's Substack blog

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
    "https://lex.substack.com/archive",
]
JSON_OUTPUT_FILE = "fintech_blueprint.json"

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
    Extracts article URLs, dates, titles, and HTML snippets from Fintech Blueprint (Substack) HTML content.
    Returns list of tuples: (absolute_url, date_str, title, html_snippet)
    """
    matches = []
    print(f"[{current_index_page_url}] Reviewing HTML content with BeautifulSoup...")
    soup = BeautifulSoup(html_content, 'lxml')

    final_article_cards_to_process = []
    
    # Primary strategy: Use 'div.portable-archive-list' as the main container
    article_list_container = soup.select_one("div.portable-archive-list")
    if article_list_container:
        month_groupers = article_list_container.find_all('div', recursive=False)
        print(f"  [{current_index_page_url}] Found {len(month_groupers)} potential month groupers in 'div.portable-archive-list'.")
        
        for i, month_grouper_candidate in enumerate(month_groupers):
            is_candidate_an_article = False
            lock_icon_direct = month_grouper_candidate.select_one('svg.lucide-lock, div.icon-cvHqCn svg')
            # Using common title selectors for validation
            title_link_direct = month_grouper_candidate.select_one('a[href*="/p/"][class*="clamp-"], a[href*="/p/"].pencraft') 
            time_tag_direct = month_grouper_candidate.find('time', class_="date-rtYe1v", attrs={'datetime': True})
            if not time_tag_direct: # Fallback for time tag validation
                time_tag_direct = month_grouper_candidate.find('time', attrs={'datetime': True})

            if title_link_direct and time_tag_direct and not lock_icon_direct:
                final_article_cards_to_process.append(month_grouper_candidate)
                is_candidate_an_article = True
            
            if not is_candidate_an_article: 
                processed_articles_from_candidate = False
                actual_items_list_container = month_grouper_candidate.find('div', recursive=False)
                
                if actual_items_list_container:
                    items_in_group = actual_items_list_container.find_all('div', recursive=False)
                    for item_div in items_in_group:
                        lock_icon = item_div.select_one('svg.lucide-lock, div.icon-cvHqCn svg')
                        if lock_icon:
                            continue 

                        title_link = item_div.select_one('a[href*="/p/"][class*="clamp-"], a[href*="/p/"].pencraft')
                        time_tag = item_div.find('time', class_="date-rtYe1v", attrs={'datetime': True})
                        if not time_tag: # Fallback for time tag validation
                            time_tag = item_div.find('time', attrs={'datetime': True})

                        if title_link and time_tag:
                            final_article_cards_to_process.append(item_div)
                            processed_articles_from_candidate = True
                
                # If the above nested structure didn't yield articles for this month_grouper_candidate,
                # or if actual_items_list_container was None,
                # check if month_grouper_candidate's direct children are articles.
                if not processed_articles_from_candidate:
                    direct_child_divs = month_grouper_candidate.find_all('div', recursive=False)
                    for child_div in direct_child_divs:
                        # Avoid reprocessing if child_div was the actual_items_list_container and items were processed from it
                        # (though processed_articles_from_candidate=False implies this path is for when that didn't happen)
                        if child_div == actual_items_list_container and processed_articles_from_candidate: 
                            continue

                        lock_icon_child = child_div.select_one('svg.lucide-lock, div.icon-cvHqCn svg')
                        if lock_icon_child:
                            continue
                        
                        title_link_child = child_div.select_one('a[href*="/p/"][class*="clamp-"], a[href*="/p/"].pencraft')
                        time_tag_child = child_div.find('time', class_="date-rtYe1v", attrs={'datetime': True})
                        if not time_tag_child: # Fallback for time tag validation
                            time_tag_child = child_div.find('time', attrs={'datetime': True})

                        if title_link_child and time_tag_child:
                            final_article_cards_to_process.append(child_div)
    
    if not final_article_cards_to_process and soup: 
        print(f"  [{current_index_page_url}] Primary structured search for articles failed or yielded no results. Trying broader fallbacks.")
        fallback_cards = soup.select('article.post-preview, div.post-preview, div.pencraft > div > div[role="article"]')
        if not fallback_cards:
            fallback_cards = soup.select('div[class*="portable-archive-list__item"], div[class*="post-card"]')
        
        temp_processed_fallback_cards = []
        for card_candidate in fallback_cards:
            lock_icon = card_candidate.select_one('svg.lucide-lock, div.icon-cvHqCn svg')
            if lock_icon:
                continue 

            title_link = card_candidate.select_one('a[href*="/p/"][class*="clamp-"], a[href*="/p/"].pencraft, h2 > a[href*="/p/"], h3 > a[href*="/p/"]')
            time_tag = card_candidate.find('time', class_="date-rtYe1v", attrs={'datetime': True})
            if title_link and time_tag:
                temp_processed_fallback_cards.append(card_candidate)
        final_article_cards_to_process = temp_processed_fallback_cards 
        
        if final_article_cards_to_process:
            print(f"  [{current_index_page_url}] Found {len(final_article_cards_to_process)} potential articles using fallback selectors.")

    if not final_article_cards_to_process:
         print(f"  [{current_index_page_url}] No article cards found with any attempted selectors. Page might be structured differently or empty.")
         return matches

    print(f"  [{current_index_page_url}] Total {len(final_article_cards_to_process)} unique article cards identified for detail extraction.")

    for i, card in enumerate(final_article_cards_to_process):
        article_url = None
        date_str = None
        title_text = "N/A"
        html_snippet_text = "N/A"
        
        # Adjusted selector priority for Substack general compatibility
        title_link_tag = card.select_one('a.pencraft[href*="/p/"][class*="clamp"], a.clamp-y7pNm8[href*="/p/"]')
        if not title_link_tag:            
            title_link_tag = card.select_one('h2 > a[href*="/p/"], h3 > a[href*="/p/"]')
        if not title_link_tag:
            title_link_tag = card.select_one('a.pencraft[href*="/p/"]') # More general .pencraft link
        if not title_link_tag:
            title_link_tag = card.select_one('a[href*="/p/"]') # Any link with /p/

        if title_link_tag and title_link_tag.get('href'):
            raw_url = title_link_tag['href'].strip()
            if not raw_url.startswith(('http://', 'https://')):
                parsed_base = urlparse(current_index_page_url) 
                effective_base_for_join = f"{parsed_base.scheme}://{parsed_base.netloc}"
                article_url = urljoin(effective_base_for_join, raw_url)
            else:
                article_url = raw_url
            
            title_text = title_link_tag.get_text(strip=True)
            html_snippet_text = title_text

            # Refine title if it's too short or looks like a placeholder, and not already part of a heading in the link
            if (len(title_text) < 15 or "untitled" in title_text.lower()) and not title_link_tag.find_parent(['h2','h3']):
                h_tag = card.find(['h2', 'h3'])
                if h_tag and h_tag.get_text(strip=True):
                    h_text = h_tag.get_text(strip=True)
                    if h_text != title_text and (len(h_text) > len(title_text) or title_text.startswith("http")):
                        title_text = h_text

        time_tag = card.find('time', class_="date-rtYe1v", attrs={'datetime': True})
        if not time_tag:
            time_tag = card.find('time', attrs={'datetime': True})
            
        if time_tag:
            date_str = time_tag['datetime'].strip()

        if article_url and date_str and title_text and title_text != "N/A":
            if not html_snippet_text or html_snippet_text == "N/A" or len(html_snippet_text) < 10:
                p_tag_snippet = card.find('p')
                if p_tag_snippet and len(p_tag_snippet.get_text(strip=True)) > 10:
                    html_snippet_text = p_tag_snippet.get_text(strip=True)
                elif title_text and title_text != "Title N/A - Check Extraction":
                    html_snippet_text = title_text
                else:
                    html_snippet_text = "Snippet N/A"
            
            matches.append((article_url, date_str, title_text, html_snippet_text))
        else: 
             print(f"    Incomplete extraction for card {i+1} (final check): URL={article_url}, Date={date_str}, Title='{title_text[:50]}...'. Card HTML: {str(card)[:100]}...")

    if not matches:
        print(f"  [{current_index_page_url}] No complete article details (URL, date, title) extracted after all processing for this page.")
    else:
        print(f"  [{current_index_page_url}] Successfully extracted {len(matches)} articles from this page.")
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
    print(f"[SYSTEM] Cutoff date for recent articles: {cutoff_date.strftime('%Y-%m-%d %H:%M:%S %Z')}")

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
                                print(f"      ADDED (RECENT & NEW): URL='{url}', Date='{published_dt.strftime('%Y-%m-%d')}', Title='{title[:30]}...'")
                            else: 
                                print(f"      IGNORED (RECENT BUT DUPLICATE URL): URL='{url}', Title='{title[:30]}...'")
                        else:
                            print(f"      DISCARDED (OLD): URL='{url}', Date='{published_dt.strftime('%Y-%m-%d')}', Title='{title[:30]}...'")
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
    print(f"--- Starting Fintech Blueprint Scraper (Target: {cutoff_date.strftime('%Y-%m-%d')}) ---")

    if not GEMINI_LIBRARY_AVAILABLE:
        print("FintechBlueprint: Gemini library not available. LLM tasks will be skipped.")

    articles_metadata_from_index = await crawl_index_and_collect(cutoff_date)
    
    if not articles_metadata_from_index:
        print("FintechBlueprint: No new articles found from index pages within the cutoff date. Exiting.")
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
                "source": "FintechBlueprint", 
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

    print(f"--- Fintech Blueprint Scraper Finished. Prepared {len(output_articles_list)} articles. ---")
    return output_articles_list