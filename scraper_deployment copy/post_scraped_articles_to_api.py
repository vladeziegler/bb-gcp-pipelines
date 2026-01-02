import asyncio
import google.generativeai as genai
import logging
import os
from datetime import datetime, timedelta, timezone
import json
from urllib.parse import urlparse
from typing import Optional, List, Dict, Any
from dotenv import load_dotenv

from supabase_articles_client import SupabaseArticlesRepository

# --- Robust .env loading for local development ---
# This dynamically finds the .env file in the project root and loads it.
# It's safe for Cloud Run because it won't overwrite existing environment variables.
# Script: .../Project_Metal/newsletter_GCP_pipelines/scraper_deployment copy/post_scraped_articles_to_api.py
# .env:   .../Project_Metal/.env
# Path: script_dir (scraper_deployment copy) -> newsletter_GCP_pipelines -> Project_Metal
script_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(os.path.dirname(script_dir))  # Go up 2 levels to Project_Metal
env_path = os.path.join(project_root, '.env')
load_dotenv(dotenv_path=env_path)

# --- Configuration ---
# Environment variables will be loaded by the service that runs this script.
# Support both GEMINI_API_KEY and GOOGLE_API_KEY for flexibility
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
EMBEDDING_MODEL = "models/embedding-001"
MAX_CONTENT_LENGTH_FOR_EMBEDDING = 19000 # Characters, ensure this is under Gemini API limits too
CUTOFF_DAYS = int(os.getenv("NEWS_SCRAPER_CUTOFF_DAYS", 7))
PROCESS_LIMIT_PER_SCRAPER = None # Set to a number for testing, e.g., 2, or None to process all

# --- Logger Setup ---
logging.basicConfig(level=logging.INFO, format='[%(asctime)s] [%(levelname)s] [%(module)s] %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
logger = logging.getLogger(__name__)

if not GEMINI_API_KEY:
    logger.error("GEMINI_API_KEY not found in environment variables. Embedding generation will fail.")
    # Potentially exit or allow running without embeddings if your API handles that
else:
    genai.configure(api_key=GEMINI_API_KEY)

# --- Import scraper main functions ---
# Assuming these files are in the same directory or accessible via Python path
try:
    from FintechBluePrint import main as blueprint_main
    logger.info("Successfully imported FintechBluePrint.main")
except ImportError as e:
    logger.error(f"Failed to import FintechBluePrint.main: {e}")
    blueprint_main = None

try:
    from FintechBusinessWeekly import main as business_weekly_main
    logger.info("Successfully imported FintechBusinessWeekly.main")
except ImportError as e:
    logger.error(f"Failed to import FintechBusinessWeekly.main: {e}")
    business_weekly_main = None

try:
    from FintechUnderTheHood import main as under_the_hood_main
    logger.info("Successfully imported FintechUnderTheHood.main")
except ImportError as e:
    logger.error(f"Failed to import FintechUnderTheHood.main: {e}")
    under_the_hood_main = None

try:
    from FintechBrainfood import main as brainfood_main
    logger.info("Successfully imported FintechBrainfood.main")
except ImportError as e:
    logger.error(f"Failed to import FintechBrainfood.main: {e}")
    brainfood_main = None

try:
    from ThisWeekInFintech import main as twif_main
    logger.info("Successfully imported ThisWeekInFintech.main")
except ImportError as e:
    logger.error(f"Failed to import ThisWeekInFintech.main: {e}")
    twif_main = None

try:
    from ConnectingTheDots import main as ctd_main
    logger.info("Successfully imported ConnectingTheDots.main")
except ImportError as e:
    logger.error(f"Failed to import ConnectingTheDots.main: {e}")
    ctd_main = None

try:
    from FintechWrapUp import main as fintech_wrap_up_main
    logger.info("Successfully imported FintechWrapUp.main")
except ImportError as e:
    logger.error(f"Failed to import FintechWrapUp.main: {e}")
    fintech_wrap_up_main = None

SCRAPERS_TO_RUN = [
    ("FintechBluePrint", blueprint_main),
    ("FintechBusinessWeekly", business_weekly_main),
    ("FintechUnderTheHood", under_the_hood_main),
    ("FintechBrainfood", brainfood_main),
    ("ThisWeekInFintech", twif_main),
    ("ConnectingTheDots", ctd_main),
    ("FintechWrapUp", fintech_wrap_up_main)
]

# --- Helper Functions (Adapted from test_create_article_with_embeddings.py) ---

async def get_embedding(text_to_embed: str, task_type: str = "RETRIEVAL_DOCUMENT", title: Optional[str] = None) -> Optional[List[float]]:
    """Generates an embedding for the given text using the Gemini API."""
    if not GEMINI_API_KEY:
        logger.warning("No GEMINI_API_KEY configured. Skipping embedding generation.")
        return None
    if not text_to_embed:
        logger.warning("Received empty text for embedding, returning None.")
        return None
    try:
        # Truncate if text_to_embed is too long (Gemini has a limit, e.g. 32k tokens, less for older models or specific task types)
        # A character limit is a rough proxy. A better approach might be token counting if exact limits are known.
        # The embedding model "models/embedding-001" has a max token limit of 2048.
        # Let's assume an average of 4-5 chars per token, so roughly 8000-10000 chars.
        # The API error for "models/embedding-001" is "Resourc Exhausted" often due to exceeding 2048 tokens.
        # Max input text length for embedding-001 is 10k characters.
        # Let's use MAX_CONTENT_LENGTH_FOR_EMBEDDING defined globally.
        
        if len(text_to_embed) > MAX_CONTENT_LENGTH_FOR_EMBEDDING:
            logger.warning(f"Text for embedding is too long ({len(text_to_embed)} chars), truncating to {MAX_CONTENT_LENGTH_FOR_EMBEDDING} chars. Title: '{title if title else 'N/A'}'")
            text_to_embed = text_to_embed[:MAX_CONTENT_LENGTH_FOR_EMBEDDING]

        # logger.info(f"Generating embedding for text (first 50 chars): '{text_to_embed[:50]}...' with task_type: {task_type}, title: {title}")
        result = await genai.embed_content_async(
            model=EMBEDDING_MODEL,
            content=text_to_embed,
            task_type=task_type,
            title=title
        )
        return result['embedding']
    except Exception as e:
        logger.error(f"Error generating embedding for text '{text_to_embed[:50]}...' (Title: {title}): {e}")
        return None

def get_source_from_url(url_str: str) -> str:
    if not url_str:
        return "Unknown Source"
    try:
        parsed_url = urlparse(url_str)
        return parsed_url.netloc or "Unknown Source"
    except Exception:
        return "Unknown Source"

def format_publication_date(article_data: dict) -> Optional[str]:
    """
    Attempts to get a valid ISO date string from article data.
    Uses 'publication_date_str' (expected to be ISO) or 'published_on' (YYYY-MM-DD).
    """
    pub_date_iso_str = article_data.get("publication_date_str")
    if pub_date_iso_str:
        try:
            # Validate if it's already a good ISO format, or reformat if needed
            datetime.fromisoformat(pub_date_iso_str.replace('Z', '+00:00')) # Validate
            return pub_date_iso_str
        except ValueError:
            logger.warning(f"Invalid 'publication_date_str' format: {pub_date_iso_str}. Trying to parse then reformat for article: {article_data.get('title', 'N/A')}")
            # Attempt to parse it flexibly and reformat to strict ISO with UTC
            try:
                dt_obj = datetime.fromisoformat(pub_date_iso_str.replace('Z', '')) # try without Z first
                if dt_obj.tzinfo is None or dt_obj.tzinfo.utcoffset(dt_obj) is None:
                    dt_obj = dt_obj.replace(tzinfo=timezone.utc)
                return dt_obj.isoformat()
            except ValueError:
                logger.warning(f"Could not re-parse 'publication_date_str': {pub_date_iso_str}. Falling back to 'published_on'.")


    published_on_str = article_data.get("published_on") # Expected "YYYY-MM-DD"
    if published_on_str:
        try:
            dt_obj = datetime.strptime(published_on_str, "%Y-%m-%d")
            # Convert to ISO format, midnight UTC
            return dt_obj.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=timezone.utc).isoformat()
        except ValueError:
            logger.warning(f"Could not parse 'published_on' date: {published_on_str} for article: {article_data.get('title', 'N/A')}. Setting to None.")
            return None
    
    logger.warning(f"No valid publication date found for article titled: {article_data.get('title', 'N/A')}")
    return None

# --- Scraper Execution and API Posting Logic ---

async def run_single_scraper(scraper_name: str, scraper_func: callable, api_key: str, cutoff: datetime) -> List[Dict[str, Any]]:
    """Runs a single scraper and returns its article data."""
    if scraper_func:
        logger.info(f"--- Starting scraper: {scraper_name} ---")
        try:
            # The individual scraper main functions now return a list of article dicts
            articles = await scraper_func(google_api_key=api_key, cutoff_date=cutoff)
            logger.info(f"--- Scraper {scraper_name} finished. Found {len(articles)} articles. ---")
            return articles
        except Exception as e:
            logger.error(f"Error running scraper {scraper_name}: {e}", exc_info=True)
            return []
    else:
        logger.warning(f"Scraper function for {scraper_name} not available. Skipping.")
        return []

async def process_and_post_article(article_data: Dict[str, Any], supabase_repo: SupabaseArticlesRepository, unique_url_suffix: str):
    """Processes a single article (generates embeddings) and inserts it to Supabase."""
    title = article_data.get("title", "")
    article_url = article_data.get("url")
    snippet = article_data.get("snippet", "")
    html_content = article_data.get("content", "")
    article_type = article_data.get("article_type", "N/A")
    coverage_area = article_data.get("coverage_area", "N/A")
    source_from_data = article_data.get("source")

    if not article_url:
        logger.warning(f"Skipping article due to missing 'url': {title}")
        return False

    final_url = f"{article_url}{unique_url_suffix}" if unique_url_suffix else article_url
    
    content_for_embedding = html_content

    publication_date_iso = article_data.get("published_at")
    if not publication_date_iso:
        publication_date_iso = format_publication_date(article_data)
        if not publication_date_iso:
            logger.warning(f"Article '{title[:60]}...' missing a valid parseable publication date. It will be posted with null. Original data: {article_data.get('published_at')}")

    logger.info(f"Generating embeddings for: {title[:60]}...")
    title_emb = await get_embedding(title, task_type="RETRIEVAL_DOCUMENT", title="Article Title")
    snippet_emb = await get_embedding(snippet, task_type="RETRIEVAL_DOCUMENT", title=f"Snippet for: {title}")
    content_emb = await get_embedding(content_for_embedding, task_type="RETRIEVAL_DOCUMENT", title=f"Content for: {title}")

    combined_text_for_embedding = f"Title: {title}\nSnippet: {snippet}\nContent: {content_for_embedding}"
    combined_emb = await get_embedding(combined_text_for_embedding, task_type="RETRIEVAL_DOCUMENT", title=f"Combined content for: {title}")

    article_payload = {
        "title": title,
        "source": source_from_data if source_from_data else get_source_from_url(article_url),
        "url": final_url, 
        "snippet": snippet,
        "content": html_content,
        "published_at": publication_date_iso,
        "embedding": combined_emb,
        "title_embedding": title_emb,
        "snippet_embedding": snippet_emb,
        "content_embedding": content_emb,
        "article_type": article_type,
        "coverage_area": coverage_area,
    }
    
    try:
        # Use Supabase upsert to insert or update the article
        article_id = await asyncio.to_thread(supabase_repo.upsert_article, article_payload)
        
        if article_id is not None:
            logger.info(f"Successfully created/updated article '{title[:60]}...': ID {article_id}, URL: {final_url}")
            return True
        else:
            logger.error(f"Failed to insert article '{title[:60]}...' (URL: {final_url})")
            return False
    except Exception as e:
        logger.error(f"Unexpected error processing/posting article '{title[:60]}...' (URL: {final_url}): {e}", exc_info=True)
    return False

async def orchestrate_scraping_and_posting(unique_url_suffix_for_testing: str = ""):
    """
    Main orchestration function.
    It scrapes articles from all sources, processes them, and inserts them to Supabase.
    """
    logger.info(f"--- Starting Orchestration: Scraping and Posting to Supabase ---")
    
    if not GEMINI_API_KEY:
        logger.warning("GEMINI_API_KEY is not set. Embeddings will not be generated.")

    # Initialize Supabase repository
    try:
        supabase_repo = SupabaseArticlesRepository()
        if not supabase_repo.test_connection():
            logger.error("Failed to connect to Supabase. Aborting orchestration.")
            return
    except ValueError as e:
        logger.error(f"Failed to initialize Supabase repository: {e}")
        return

    calculated_cutoff_date = datetime.now(timezone.utc) - timedelta(days=CUTOFF_DAYS)
    logger.info(f"Global cutoff date set to: {calculated_cutoff_date.strftime('%Y-%m-%d %H:%M:%S %Z')} ({CUTOFF_DAYS} days ago)")

    all_collected_articles: List[Dict[str, Any]] = []
    successful_scraper_runs = 0
    failed_scraper_runs = 0

    for name, func in SCRAPERS_TO_RUN:
        if func:
            articles_from_scraper = await run_single_scraper(name, func, GEMINI_API_KEY, calculated_cutoff_date)
            if articles_from_scraper: # Could be an empty list if scraper ran but found nothing
                all_collected_articles.extend(articles_from_scraper)
                successful_scraper_runs +=1
            elif articles_from_scraper == []: # Scraper ran successfully but found 0 articles matching criteria
                logger.info(f"Scraper {name} ran successfully but found 0 articles for the period.")
                successful_scraper_runs +=1 # Still a successful run of the scraper itself
            else: # Scraper failed (run_single_scraper returns [] on error or if func is None)
                failed_scraper_runs +=1
        else:
            logger.warning(f"Scraper {name} was not imported correctly. Skipping.")
            failed_scraper_runs += 1
            
    logger.info(f"--- All scrapers finished. ---")
    logger.info(f"Scraper Run Summary: {successful_scraper_runs} successful, {failed_scraper_runs} failed/skipped.")
    logger.info(f"Total articles collected from all scrapers: {len(all_collected_articles)}")

    if not all_collected_articles:
        logger.info("No articles collected from any scraper. Nothing to insert to Supabase.")
        return

    successfully_posted_count = 0
    failed_to_post_count = 0

    for i, article_data in enumerate(all_collected_articles):
        if PROCESS_LIMIT_PER_SCRAPER is not None and i >= PROCESS_LIMIT_PER_SCRAPER * len(SCRAPERS_TO_RUN): # Rough global limit
            logger.info(f"Reached a global processing limit for testing. Processed around {i} articles.")
            break

        logger.info(f"Preparing to process and insert article {i+1}/{len(all_collected_articles)}: {article_data.get('title', 'N/A')[:60]}...")
        success = await process_and_post_article(article_data, supabase_repo, unique_url_suffix_for_testing)
        if success:
            successfully_posted_count += 1
        else:
            failed_to_post_count += 1

    logger.info(f"--- Supabase Insertion Finished ---")
    logger.info(f"Successfully inserted {successfully_posted_count} articles to Supabase.")
    logger.info(f"Failed to insert {failed_to_post_count} articles to Supabase.")
    logger.info(f"--- Orchestration Complete ---")

if __name__ == "__main__":
    # Ensure your FastAPI server (e.g., `python Project_Metal/api/main_simple.py`) is running.
    # You can add a command-line argument to pass a unique suffix for testing if desired.
    # Example: python post_scraped_articles_to_api.py --suffix -test-$(date +%s)
    
    # For simplicity, suffix is empty by default.
    test_suffix = "" 
    # Example for adding a suffix during testing to avoid DB conflicts if URLs must be unique:
    # test_suffix = f"-testrun-{int(datetime.now().timestamp())}"
    # logger.info(f"Using URL suffix for testing (if any): '{test_suffix}'")

    asyncio.run(orchestrate_scraping_and_posting(unique_url_suffix_for_testing=test_suffix)) 