# Connecting the Dots in FinTech
# Fetch news from the Connecting the Dots in FinTech blog
import os
import dotenv
dotenv.load_dotenv()

GEMINI_API_KEY_NEWS = os.getenv("GEMINI_API_KEY_NEWS")
gemini_api_key = GEMINI_API_KEY_NEWS
import re
import asyncio
import json # Added for JSON output
from datetime import datetime, timedelta, timezone
from bs4 import BeautifulSoup # Added for HTML parsing
from urllib.parse import urljoin # To correctly join relative URLs

from crawl4ai import AsyncWebCrawler, CrawlerRunConfig # Added CrawlerRunConfig for potential future use

# Import the centralized snippet generator
from snippetGenerator import generate_gemini_snippet, categorize_article_with_gemini, GEMINI_LIBRARY_AVAILABLE

# GOOGLE_API_KEY will be passed to main()
# try:
#     import google.generativeai as genai
#     GEMINI_LIBRARY_AVAILABLE = True
# except ImportError:
#     GEMINI_LIBRARY_AVAILABLE = False
#     print("Google Generative AI library not available. Install with: pip install google-generativeai")

INDEX_PAGES = [
    "https://www.connectingthedotsinfin.tech/page/2",
    "https://www.connectingthedotsinfin.tech/tag/daily-news/"
]
JSON_OUTPUT_FILE = "connecting_the_dots.json"

# ---- helpers ---------------------------------------------------------------

# Regex to find the earliest reliable end-of-main-content delimiter
# OR-joins several patterns. Captures content *before* the delimiter (main_part_raw)
# and content *from* the delimiter onwards (sub_part_raw).
# Uses re.IGNORECASE, re.MULTILINE, re.UNICODE, re.DOTALL
END_OF_MAIN_CONTENT_DELIMITER_RE = re.compile(
    r"^(?P<main_part_raw>.*?)" # Non-greedy capture of main content from the start
    r"(?P<delimiter_found>(?:"  # Start of non-capturing group for OR'ed delimiters
    # Specific signature (most precise)
    r"\.\s*Read more global FinTech industry updates below 👇 and I'll be back with more tomorrow!\s*Cheers,\s*_Marcel_\s*\n### INSIGHTS"
    # General "INSIGHTS" headings (captures the heading itself as start of sub_part_raw)
    r"|\n\s*(?:###\s*INSIGHTS|\*\*INSIGHTS\*\*|INSIGHTS:)"
    # HTML <hr> tag
    r"|<hr\s*/?>"
    # Markdown horizontal rules --- or ***
    r"|\n\s*(?:---|\*\*\*)\s*\n"
    # "Read more ... below" with or without emoji (less specific, so later in OR)
    r"|Read more global FinTech industry updates below(?:\s*👇)?"
    # "Cheers, Marcel" or "Cheers," sign-offs (also less specific)
    r"|Cheers,\s*(?:_Marcel_)?"
    r"))" # End of non-capturing group for OR'ed delimiters
    r"(?P<sub_part_raw>.*)$", # Capture everything after the delimiter as sub_part_raw
    re.IGNORECASE | re.MULTILINE | re.UNICODE | re.DOTALL
)

def split_main_and_subcontent(original_markdown: str) -> tuple[str, str]:
    """
    Splits original markdown into main content and subcontent using END_OF_MAIN_CONTENT_DELIMITER_RE.
    The split happens *before* the delimiter.
    Returns: (main_part_raw, sub_part_raw)
    """
    if not original_markdown or not isinstance(original_markdown, str):
        print("    [SPLIT_CONTENT] Input markdown is empty or not a string.")
        return "", ""

    match = END_OF_MAIN_CONTENT_DELIMITER_RE.search(original_markdown)
    if match:
        main_part_raw = match.group("main_part_raw").strip()
        # sub_part_raw includes the delimiter itself and everything after
        sub_part_raw = (match.group("delimiter_found") + match.group("sub_part_raw")).strip()
        print(f"    [SPLIT_CONTENT] Delimiter found. Main len: {len(main_part_raw)}, Sub len: {len(sub_part_raw)}. Delimiter: '{match.group('delimiter_found')[:50]}...'")
        return main_part_raw, sub_part_raw
    else:
        print("    [SPLIT_CONTENT] No delimiter found. Entire content considered main.")
        return original_markdown.strip(), ""


# DATE_RE is no longer the primary method for date extraction but can be kept for other potential uses or removed.
# For this revision, we will rely on the <time> tag's datetime attribute.

def extract_article_details_from_html_bs(html_content: str, base_url: str, current_index_page_url: str):
    """
    Extracts article URLs, dates, titles, and snippets from HTML content.
    Returns list of tuples: (absolute_url, date_str, title, snippet)
    """
    matches = []
    print(f"[{current_index_page_url}] Reviewing HTML content with BeautifulSoup for article links, dates, titles, and snippets...")
    soup = BeautifulSoup(html_content, 'lxml')

    article_card_selectors = [
        'article.gh-card.post.large', 
        'article.gh-card'             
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

        link_tag = card.find('a', class_=['gh-card-link', 'post-card-image-link', 'gh-post-preview-image']) 
        if not link_tag: 
            link_tag = card.find('a', href=True) 
        
        if link_tag and link_tag.get('href'):
            article_url = urljoin(base_url, link_tag['href'].strip())
            
            title_element = link_tag.select_one('div > header > h3.gh-card-title') 
            if not title_element:
                title_element = link_tag.select_one('header > h3') 
            if not title_element:
                 title_element = link_tag.select_one('h3') 
            
            if title_element:
                title_text = title_element.get_text(strip=True)
            elif link_tag.get_text(strip=True): 
                title_text = link_tag.get_text(strip=True).splitlines()[0] if link_tag.get_text(strip=True) else "N/A"

            snippet_element = link_tag.select_one('div > p.gh-card-excerpt')
            if not snippet_element:
                snippet_element = link_tag.select_one('div > div.gh-card-excerpt')
            if not snippet_element: 
                link_content_div = link_tag.find('div') 
                if link_content_div:
                    potential_snippets = link_content_div.find_all('div', recursive=False) 
                    for pot_snip in potential_snippets:
                        if not pot_snip.find('header') and not pot_snip.find('footer') and not pot_snip.find('figure') and pot_snip.get_text(strip=True):
                            snippet_element = pot_snip
                            break 
            
            if snippet_element:
                snippet_text = snippet_element.get_text(strip=True)
        else:
            print(f"  [{current_index_page_url}] Unique Card {i+1}: Could not find a primary link <a> tag with href. Card HTML snippet: {str(card)[:200]}...")

        time_tag = card.select_one('time.gh-card-date')
        if time_tag and time_tag.get('datetime'):
            date_str = time_tag['datetime'].strip()
        else:
            print(f"  [{current_index_page_url}] Unique Card {i+1} (URL: {article_url}): Could not find <time class='gh-card-date'> with a datetime attribute. Card HTML snippet: {str(card)[:200]}...")

        if article_url and date_str:
            matches.append((article_url, date_str, title_text, snippet_text))
            print(f"  [{current_index_page_url}] Extracted from Unique Card {i+1}: URL='{article_url}', Date='{date_str}', Title='{title_text[:50]}...', Snippet='{snippet_text[:50]}...'")
        elif article_url:
            print(f"  [{current_index_page_url}] Extracted from Unique Card {i+1}: URL='{article_url}', Title='{title_text[:50]}...', but NO DATE found.")
        elif date_str:
             print(f"  [{current_index_page_url}] Extracted from Unique Card {i+1}: Date='{date_str}', but NO URL or title found.")

    if not matches:
        print(f"  [{current_index_page_url}] No complete article details (URL, date, title, snippet) extracted from any unique cards.")
    return matches

def parse_date_from_datetime_attr(date_str: str) -> datetime:
    """Parses YYYY-MM-DD date string."""
    return datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)

# Removed local generate_gemini_snippet function
# async def generate_gemini_snippet(title: str, content: str, google_api_key: str) -> str:
#     ... (old implementation) ...

# ---- main ------------------------------------------------------------------
async def crawl_index_and_collect(cutoff_date: datetime):
    recent_articles_data = [] 
    # cutoff = datetime.now(timezone.utc) - timedelta(days=7) # Cutoff date is now passed in
    print(f"[SYSTEM] Cutoff date for recent articles: {cutoff_date.strftime('%Y-%m-%d %H:%M:%S %Z')}")

    async with AsyncWebCrawler() as crawler:
        for idx_url in INDEX_PAGES:
            print(f"\n[INDEX PROCESSING] Starting for: {idx_url}")
            try:
                result = await crawler.arun(url=idx_url)
                print(f"  [{idx_url}] Successfully fetched. HTML content length: {len(result.html)} characters.")
                extracted_details = extract_article_details_from_html_bs(result.html, idx_url, idx_url)

                print(f"  [{idx_url}] Filtering {len(extracted_details)} extracted articles against cutoff {cutoff_date.strftime('%Y-%m-%d %Z')}...")
                for url, date_str_from_attr, title, snippet in extracted_details:
                    try:
                        published = parse_date_from_datetime_attr(date_str_from_attr)
                        print(f"    [{idx_url}] URL='{url}', Date(attr)='{date_str_from_attr}', Parsed='{published.strftime('%Y-%m-%d %Z')}', Title='{title[:30]}...'")
                        if published >= cutoff_date: # Use passed cutoff_date
                            recent_articles_data.append((url, published, title, snippet))
                            print(f"      [{idx_url}] KEPT (RECENT): URL='{url}', Title='{title[:30]}...'")
                        else:
                            print(f"      [{idx_url}] DISCARDED (OLD): URL='{url}', Title='{title[:30]}...'")
                    except ValueError as e:
                        print(f"    [{idx_url}] ERROR parsing date for URL='{url}', RawDate(attr)='{date_str_from_attr}'. Error: {e}")
                        continue
            except Exception as e:
                print(f"  [{idx_url}] ERROR processing index page: {e}")
                continue
    
    unique_articles_data = sorted(list(set(recent_articles_data)), key=lambda x: x[1], reverse=True)
    
    print(f"\n[SYSTEM] Total unique recent articles to fetch full content for: {len(unique_articles_data)}")
    for url, pub_date, title, snippet in unique_articles_data:
        print(f"  - URL: {url} (Date: {pub_date.strftime('%Y-%m-%d')}, Title: {title[:50]}..., Snippet: {snippet[:50]}...)")
    return unique_articles_data 

async def crawl_articles(articles_metadata):
    content_by_url = {} 
    if not articles_metadata:
        print("[SYSTEM] No recent articles to crawl for full content.")
        return content_by_url

    print("\n[ARTICLE CRAWLING] Starting to fetch full markdown for recent articles...")
    async with AsyncWebCrawler() as crawler:
        tasks = []
        for url, pub_date, title, snippet in articles_metadata: 
            print(f"  Queueing crawl for: {url} (Date: {pub_date.strftime('%Y-%m-%d')}, Title: {title[:30]}...)")
            tasks.append(crawler.arun(url=url)) 
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        print("\n[ARTICLE RESULTS] Processing results...")
        for i, res in enumerate(results):
            url, _, _, _ = articles_metadata[i] 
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
                    "related_articles": related_article_urls 
                }
                print(f"    Stored content for {url}. Main (cleaned): {len(cleaned_main_part)} chars, Sub (cleaned): {len(cleaned_sub_part)} chars, Links: {len(related_article_urls)}")
    return content_by_url

async def main(google_api_key: str, cutoff_date: datetime):
    """
    Main function to orchestrate crawling, data extraction, and snippet generation.
    Now returns a list of article data instead of writing to JSON.
    """
    print(f"--- Starting Connecting the Dots Scraper (Target: {cutoff_date.strftime('%Y-%m-%d')}) ---")

    if not GEMINI_LIBRARY_AVAILABLE:
        print("ConnectingTheDots: Gemini library not available. Snippet generation will be skipped.")

    # articles_metadata_from_index is list of (url, pub_date_obj, title, original_html_snippet)
    # Note: ConnectingTheDots.py's extract_article_details_from_html_bs doesn't include region, so it's not in the tuple.
    articles_metadata_from_index = await crawl_index_and_collect(cutoff_date)
    
    if not articles_metadata_from_index:
        print("ConnectingTheDots: No new articles found from index pages within the cutoff date. Exiting.")
        return []

    # crawl_articles expects list of (url, datetime_object, title, snippet)
    articles_content_map = await crawl_articles(articles_metadata_from_index)

    output_articles_list = []
    if articles_metadata_from_index:
        print(f"\n[SYSTEM] Preparing {len(articles_metadata_from_index)} selected articles for output.")
        
        idx = 1 # Start ID from 1
        for url, pub_date_obj, title, original_html_snippet in articles_metadata_from_index:
            article_content_data = articles_content_map.get(url)
            
            main_content_str = "Error: Content not found in map."
            # subcontent_str = "" # Already initialized if needed later
            # related_links_list = [] # Already initialized if needed later
            publication_date_str = pub_date_obj.strftime("%Y-%m-%d")

            # Determine content and title to use for LLM processing
            title_for_llm = title if title else "Untitled Article"
            content_for_llm = ""

            if article_content_data:
                main_content_str = article_content_data.get("main_content", "Error: Main content key missing post-crawl.")
                # subcontent_str = article_content_data.get("subcontent", "") 
                # related_links_list = article_content_data.get("related_articles", [])
                
                if main_content_str and not main_content_str.startswith("Error:"):
                    content_for_llm = main_content_str
                elif original_html_snippet: # Fallback to original snippet if main content is bad
                    content_for_llm = original_html_snippet
                    print(f"    [LLM_PREP] Main content for '{title_for_llm[:30]}...' invalid. Using original HTML snippet for LLM tasks.")
                else: # No usable content
                    print(f"    [LLM_PREP] No usable content for LLM for '{title_for_llm[:30]}...'.")

            else:
                print(f"  WARNING: No content map entry for URL {url} (Title: {title_for_llm[:30]}). Likely crawl failure or skipped.")
                if original_html_snippet: # Still try to use original snippet if content map failed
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
                    if generated_snippet_value and generated_snippet_value.strip() and generated_snippet_value != "N/A (No content/title for snippet)": # Check for meaningful snippet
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
                 print(f"    [LLM_TASKS] Article title is 'Untitled Article' for '{url}'. Skipping snippet and categorization.")


            # Fallback for snippet if still N/A and original_html_snippet is better
            if llm_generated_snippet == "N/A" and original_html_snippet and isinstance(original_html_snippet, str) and len(original_html_snippet.strip()) >= 10:
                llm_generated_snippet = original_html_snippet.strip()
                print(f"      [SNIPPET_FALLBACK] Used original HTML snippet for '{title_for_llm[:30]}...' as LLM snippet was N/A.")
            
            article_data_item = {
                "id": str(idx), # Use id
                "title": title_for_llm, # Use title_for_llm
                "url": url,
                "snippet": llm_generated_snippet,
                "article_type": article_type, # Added
                "coverage_area": coverage_area, # Added
                "content": main_content_str, # This should be the primary full content
                "source": "ConnectingTheDots", # Source name
                "published_at": pub_date_obj.isoformat(), # Keep ISO format for consistency
                "scraped_at": datetime.now(timezone.utc).isoformat(),
                "embedding": "", 
                "related_urls": json.dumps(article_content_data.get("related_articles", []) if article_content_data else []), # Safely get related_articles
                "title_embedding": "", 
                "snippet_embedding": "", 
                "content_embedding": "" 
            }
            output_articles_list.append(article_data_item)
            print(f"  Processed for output: {url} (ID: {idx}, Date: {publication_date_str}, Title: {title_for_llm[:30]}...)")
            idx += 1
    else:
         print("\n[SYSTEM] No articles identified from index pages. Output list will be empty.")

    print(f"--- Connecting the Dots Scraper Finished. Prepared {len(output_articles_list)} articles. ---")
    return output_articles_list