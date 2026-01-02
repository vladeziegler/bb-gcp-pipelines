import asyncio
import httpx
import json
import logging
import os
import time # For Perplexity retry delay
import re   # For markdown processing
from datetime import datetime, timezone, timedelta # Added timedelta for Perplexity date filter
from typing import Optional, List, Dict, Any
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError # For Perplexity data validation
import numpy as np # For averaging embeddings

from supabase_research_client import SupabaseResearchRepository

# --- Configuration ---
# In a containerized environment, these will be set by the Cloud Run service configuration.
# The .env file is primarily for local development.
# Script: .../Project_Metal/newsletter_GCP_pipelines/research_deployment copy/research_service/processor.py
# .env:   .../Project_Metal/.env
# Path: script_dir (research_service) -> research_deployment copy -> newsletter_GCP_pipelines -> Project_Metal
script_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(os.path.dirname(os.path.dirname(script_dir)))  # Go up 3 levels to Project_Metal
ENV_PATH = os.path.join(project_root, '.env')
load_dotenv(dotenv_path=ENV_PATH)

# Configure logging
logging.basicConfig(level=logging.INFO, format='[%(asctime)s] [%(levelname)s] [%(name)s] %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
logger = logging.getLogger(__name__)

# --- Environment Variables ---
PERPLEXITY_API_KEY = os.getenv("PERPLEXITY_API_KEY")
# Support both GEMINI_API_KEY and GOOGLE_API_KEY for flexibility
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
EMBEDDING_MODEL = "models/embedding-001"
CHUNK_SIZE = 2500  # Characters per chunk (approx 500-600 words, well under typical byte limits after UTF-8 encoding)
CHUNK_OVERLAP = 200 # Characters of overlap between chunks

# --- Global Variables & Setup ---
if not GEMINI_API_KEY:
    logger.error("GEMINI_API_KEY not found. Embeddings will be skipped or fail.")
if not PERPLEXITY_API_KEY:
    logger.error("PERPLEXITY_API_KEY not found. Initial research fetching will fail.")
else:
    # Debug: show first/last few characters of API key to verify it's loaded
    key_preview = f"{PERPLEXITY_API_KEY[:8]}...{PERPLEXITY_API_KEY[-4:]}" if len(PERPLEXITY_API_KEY) > 12 else "***"
    logger.info(f"PERPLEXITY_API_KEY loaded: {key_preview}")

# Configure Gemini
GEMINI_LIBRARY_AVAILABLE = False
try:
    import google.generativeai as genai
    genai.configure(api_key=GEMINI_API_KEY)
    GEMINI_LIBRARY_AVAILABLE = True
    logger.info("Gemini library configured successfully.")
except ImportError:
    logger.warning("Gemini library (google.generativeai) not found. Embeddings will be skipped.")
except Exception as e:
    logger.error(f"Error configuring Gemini: {e}. Embeddings will be skipped.")

# Configure Crawl4AI (for fetching full content)
CRAWL4AI_AVAILABLE = False
try:
    from crawl4ai import AsyncWebCrawler
    CRAWL4AI_AVAILABLE = True
    logger.info("Crawl4AI library found.")
except ImportError:
    logger.error("Crawl4AI library not found. Full content fetching will fail. Please install it: pip install crawl4ai")

# --- Pydantic Models for Perplexity Response (from research.py) ---
class ResearchItem(BaseModel):
    title: str
    snippet: str
    take_away: str
    article_url: str
    consultancy_name: str
    publication_date: str # e.g. "2024-01-01"

class PerplexityResearchResponse(BaseModel):
    research: List[ResearchItem]

# --- Helper Functions ---
MARKDOWN_LINK_PATTERN = re.compile(r'\[([^\]]+)\]\(([^)]+)\)')

def process_markdown(raw_markdown: str) -> dict:
    if not raw_markdown or not isinstance(raw_markdown, str) or raw_markdown.startswith("Error:"):
        return {"cleaned_content": raw_markdown, "related_links": []}
    extracted_links = []
    try:
        matches = MARKDOWN_LINK_PATTERN.findall(raw_markdown)
        for _text, url in matches:
            extracted_links.append(url)
        unique_links = sorted(list(set(extracted_links)))
        cleaned_content = MARKDOWN_LINK_PATTERN.sub(r'\\1', raw_markdown)
        return {"cleaned_content": cleaned_content.strip(), "related_links": unique_links}
    except Exception as e:
        logger.error(f"Error processing markdown: {e}. Returning raw content.")
        return {"cleaned_content": raw_markdown, "related_links": []}

async def fetch_full_content(url: str, crawler: 'AsyncWebCrawler') -> dict:
    if not CRAWL4AI_AVAILABLE:
        logger.error("Crawl4AI is not available. Cannot fetch full content.")
        return {"cleaned_content": "Error: Crawl4AI library not available.", "related_links": []}
    if not url or not isinstance(url, str) or not url.startswith(('http://', 'https://')):
        logger.warning(f"Invalid or missing URL for crawling: {url}")
        return {"cleaned_content": "Error: Invalid or missing URL provided.", "related_links": []}
    logger.info(f"Attempting to crawl for full content: {url}")
    try:
        result = await crawler.arun(url=url)
        if result.success and result.markdown:
            logger.info(f"Successfully crawled and got markdown for: {url} (Raw length: {len(result.markdown)})")
            return process_markdown(result.markdown)
        elif result.success and not result.markdown:
            logger.warning(f"Crawl successful but no markdown content for: {url}")
            return {"cleaned_content": "Error: Crawl successful but no markdown content returned.", "related_links": []}
        else:
            error_msg = result.error_message if hasattr(result, 'error_message') and result.error_message else "Unknown crawl error"
            logger.error(f"Crawl failed for: {url}. Error: {error_msg}")
            return {"cleaned_content": f"Error: Crawl failed. {error_msg}", "related_links": []}
    except Exception as e:
        logger.error(f"Exception during crawl for {url}: {e}")
        return {"cleaned_content": f"Error: Exception during crawl - {str(e)}", "related_links": []}

async def get_embedding(text_to_embed: Optional[str], task_type: str = "RETRIEVAL_DOCUMENT", title: Optional[str] = None) -> Optional[List[float]]:
    if not GEMINI_LIBRARY_AVAILABLE or not GEMINI_API_KEY:
        logger.warning("Gemini library/API key not available. Skipping embedding generation.")
        return None
    if not text_to_embed:
        return None
    # Direct embedding without client-side truncation, per previous request.
    # API will error if text is too long for its internal limits.
    try:
        result = await genai.embed_content_async(model=EMBEDDING_MODEL, content=text_to_embed, task_type=task_type, title=title)
        embedding = result['embedding']
        # Ensure the output is a standard Python list to prevent serialization issues with httpx
        if hasattr(embedding, 'tolist'):
            return embedding.tolist()
        return embedding
    except Exception as e:
        # Log the specific error from Gemini API, which includes payload size issues
        logger.error(f"Error generating embedding for text (title: {title if title else 'N/A'}, length: {len(text_to_embed)}): {e}")
        return None

async def get_chunked_averaged_embedding(full_text: Optional[str], task_type: str = "RETRIEVAL_DOCUMENT", title: Optional[str] = None) -> Optional[List[float]]:
    """Chunks text, gets embedding for each chunk, and returns the averaged embedding."""
    if not GEMINI_LIBRARY_AVAILABLE or not GEMINI_API_KEY:
        logger.warning("Gemini library/API key not available for chunked embedding. Skipping.")
        return None
    if not full_text:
        return None

    # Split text into chunks
    text_chunks = []
    start = 0
    while start < len(full_text):
        end = start + CHUNK_SIZE
        text_chunks.append(full_text[start:end])
        start += CHUNK_SIZE - CHUNK_OVERLAP
        if start >= len(full_text):
            break # Avoid creating an empty or tiny chunk at the very end if overlap logic causes issues
    
    if not text_chunks:
        logger.warning(f"Text chunking resulted in no chunks for title: {title if title else 'N/A'}. Original length: {len(full_text)}")
        return None

    logger.info(f"Generating embeddings for {len(text_chunks)} chunks for title: {title if title else 'N/A'} (Original length: {len(full_text)})")
    
    chunk_embeddings = []
    for i, chunk in enumerate(text_chunks):
        # Use the regular get_embedding which now logs Gemini API errors including size limits
        embedding = await get_embedding(chunk, task_type, title=f"{title if title else 'Chunk'} (chunk {i+1}/{len(text_chunks)})")
        if embedding:
            chunk_embeddings.append(embedding)
        # Optional: add a small delay between chunk embedding calls if facing rate limits
        # await asyncio.sleep(0.1)

    if not chunk_embeddings:
        logger.warning(f"No embeddings generated for any chunks of title: {title if title else 'N/A'}. Cannot average.")
        return None

    # Average the embeddings
    try:
        averaged_embedding = np.mean(np.array(chunk_embeddings), axis=0).tolist()
        logger.info(f"Successfully averaged {len(chunk_embeddings)} chunk embeddings for title: {title if title else 'N/A'}.")
        return averaged_embedding
    except Exception as e:
        logger.error(f"Error averaging chunk embeddings for title: {title if title else 'N/A'}: {e}")
        return None

def parse_publication_date(date_str: Optional[str]) -> Optional[str]:
    if not date_str or not isinstance(date_str, str): return None
    formats_to_try = [
        "%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%d %H:%M:%S",
        "%m/%d/%Y", "%B %d, %Y", "%d %B %Y", "%Y-%m-%d"]
    for fmt in formats_to_try:
        try:
            dt_obj = datetime.strptime(date_str, fmt)
            if dt_obj.hour == 0 and dt_obj.minute == 0 and dt_obj.second == 0 and not dt_obj.tzinfo:
                 dt_obj = dt_obj.replace(tzinfo=timezone.utc)
            elif not dt_obj.tzinfo:
                 dt_obj = dt_obj.replace(tzinfo=timezone.utc)
            else:
                 dt_obj = dt_obj.astimezone(timezone.utc)
            return dt_obj.isoformat(timespec='seconds')
        except ValueError: continue
    logger.warning(f"Could not parse publication date string: '{date_str}'.")
    return None

async def generate_gemini_takeaways(content: str, title: Optional[str] = None, google_api_key: Optional[str] = None) -> Optional[str]:
    """Generates key takeaways from article content using Gemini."""
    if not GEMINI_LIBRARY_AVAILABLE or not google_api_key:
        logger.warning("Gemini library or API key not available for takeaways. Skipping.")
        return None
    if not content or not isinstance(content, str) or len(content.strip()) < 50: # Basic check for meaningful content
        logger.warning(f"Insufficient or invalid content for generating takeaways (title: {title if title else 'N/A'}). Length: {len(content)}.")
        return None

    prompt = (
        f"Based on the following article titled '{title if title else 'Unspecified Title'}', "
        "extract the key takeaways. The takeaways should be comprehensive and consist of exactly 10 distinct sentences. "
        "Present these 10 sentences as a single coherent text block.\n\n"
        "Article Content:\n"
        f"""{content[:18000]}""" # Limit content length sent to Gemini to avoid exceeding limits (approx 32k tokens limit for gemini-pro, text-bison@001 might be less)
    )

    try:
        logger.info(f"Generating takeaways with Gemini for title: {title if title else 'N/A'} (Content length for prompt: {len(content[:18000])})")
        
        model = genai.GenerativeModel(model_name="gemini-2.5-pro-preview-05-06")
        response = await model.generate_content_async(prompt)
        
        if response.parts:
            generated_text = "".join(part.text for part in response.parts if hasattr(part, 'text'))
            if generated_text.strip():
                # Basic sentence count check - this is rudimentary.
                # A more robust check might involve NLP sentence tokenization.
                num_sentences = generated_text.count('.') + generated_text.count('!') + generated_text.count('?')
                if num_sentences < 7 and len(generated_text.split()) > 10: # Heuristic: if less than 7 sentences but has decent word count, log warning but use it.
                    logger.warning(f"Gemini takeaways for '{title if title else 'N/A'}' has {num_sentences} sentences, less than desired 10. Text: '{generated_text[:100]}...'" )
                elif num_sentences == 0 and not generated_text.strip(): # Truly empty
                     logger.warning(f"Gemini generated empty takeaways for title: {title if title else 'N/A'}.")
                     return None
                logger.info(f"Successfully generated takeaways for title: {title if title else 'N/A'}. Length: {len(generated_text)}")
                return generated_text.strip()
            else:
                logger.warning(f"Gemini generated empty or whitespace-only takeaways for title: {title if title else 'N/A'}.")
                return None
        else:
            # Log safety feedback if available and no parts are returned
            safety_feedback_log = ""
            if hasattr(response, 'prompt_feedback') and response.prompt_feedback:
                safety_feedback_log = f" Safety ratings: {response.prompt_feedback}"
            elif hasattr(response, 'candidates') and response.candidates and hasattr(response.candidates[0], 'finish_reason') and response.candidates[0].finish_reason != 'STOP':
                 safety_feedback_log = f" Finish reason: {response.candidates[0].finish_reason}. Safety: {response.candidates[0].safety_ratings if hasattr(response.candidates[0], 'safety_ratings') else 'N/A'}"
            logger.warning(f"No parts in Gemini response for takeaways (title: {title if title else 'N/A'}).{safety_feedback_log}")
            return None
    except Exception as e:
        logger.error(f"Error generating takeaways with Gemini for title: {title if title else 'N/A'}: {e}")
        return None

def insert_research_report_to_supabase(supabase_repo: SupabaseResearchRepository, report_data: Dict[str, Any]) -> bool:
    """Insert a research report directly to Supabase."""
    try:
        report_id = supabase_repo.insert_research_report(report_data)
        if report_id is not None:
            logger.info(f"Successfully created research report '{report_data.get('title', 'N/A')[:60]}...': ID {report_id}")
            return True
        else:
            logger.error(f"Failed to insert research report '{report_data.get('title', 'N/A')[:60]}...'")
            return False
    except Exception as e:
        logger.error(f"Unexpected error inserting report '{report_data.get('title', 'N/A')[:60]}...': {e}")
        return False

async def fetch_from_perplexity() -> List[ResearchItem]:
    logger.info("--- Starting Perplexity API Fetch ---")
    perplexity_url = "https://api.perplexity.ai/chat/completions"
    
    # Correct date filter implementation based on Perplexity's API error message
    ninety_days_ago = datetime.now() - timedelta(days=90)
    formatted_date_filter_mm_dd_yyyy = ninety_days_ago.strftime("%m/%d/%Y") # Changed to MM/DD/YYYY

    base_payload = {
        "model": "sonar", # Using the confirmed working 'sonar' model
        "messages": [
            {"role": "system", "content": "You are an expert research assistant. Rules: Return a list of articles, each with a title, snippet, take away, and url, consultancy name, and publication date. Exclude any articles that does not relate to the impact of new technologies on banks, and the banking sector as a whole. Run a comprehensive search across the web to find the most recent published articles, deep dives, and reports from consultancies. Do not show any other information than the structured list of Research objects. Return the most relevant urls. IMPORTANT: DO NOT MAKE UP ANY INFORMATION, or URL. Only return real URLs. Try to be as comprehensive as possible in the takeaways, and snippets."},
            {"role": "user", "content": "Find recent articles and reports about the impact of new technologies (e.g. AI, GenAI, Neobanks, or Web3) on the banking sector. It's important that you focus only on these technologies and their impact on banks. Impacts can be operational, strategic, or regulator, etc. Provide up to 10 relevant items. Ensure the output matches the Pydantic schema for ResearchItem provided via response_format. This means that the output should be a list of ResearchItem objects. For each article/report/research paper that you find, you need to do the following: 1. Understand the key take away from the article. 2. Return it's key information in a structured pydantic object with Research model. Where: Title: The title of the article, Snippet: A snippet of the article (4-5 sentences), and why it's important for the banking sector, Take away: All the takeaways from the article, Url: The url of the article, Consultancy name: The name of the consultancy that published the article, Publication date: The date of the article. Return up to 10 relevant urls. But do not make up urls or information. Exclude articles that are incredibly long, covering decade-long timelines from websites such as ""http://www.fintechforum.de/blog/"""}
        ],
        "search_after_date_filter": formatted_date_filter_mm_dd_yyyy, 
        "web_search_options": {"search_context_size": "high"}, # Start with high context
        "response_format": {"type": "json_schema", "json_schema": {"schema": PerplexityResearchResponse.model_json_schema()}}
    }
    headers = {"Authorization": f"Bearer {PERPLEXITY_API_KEY}", "Content-Type": "application/json"}
    context_sizes_for_retry = ["medium", "low"] # Kept user's latest change for retry, initial is high
    max_retries = len(context_sizes_for_retry)
    retry_delay_seconds = 10
    async with httpx.AsyncClient() as client:
        # Using a copy of the payload for the first attempt
        first_payload = json.loads(json.dumps(base_payload))
        logger.info(f"Perplexity API Attempt 1/{max_retries + 1} with search_context_size: 'high'")
        try:
            response = await client.post(perplexity_url, json=first_payload, headers=headers, timeout=90.0)
            response.raise_for_status()
            response_data = response.json()
            if response_data.get("choices") and response_data["choices"][0].get("message") and response_data["choices"][0]["message"].get("content"):
                content_json_str = response_data["choices"][0]["message"]["content"]
                list_research_data = json.loads(content_json_str)
                if list_research_data.get("research") and isinstance(list_research_data["research"], list) and len(list_research_data["research"]) > 0:
                    validated_data = PerplexityResearchResponse(**list_research_data)
                    logger.info(f"Successfully fetched and validated {len(validated_data.research)} research items from Perplexity on attempt 1.")
                    return validated_data.research
            logger.warning(f"Perplexity Attempt 1: 'research' field missing, not a list, or empty.")
        except (httpx.HTTPStatusError, json.JSONDecodeError, ValidationError) as e:
            logger.error(f"Perplexity Attempt 1 failed: {e}")

        # Retry logic for other context sizes
        for attempt, context_size in enumerate(context_sizes_for_retry, start=1):
            logger.info(f"Perplexity API Attempt {attempt + 1}/{max_retries + 1} with search_context_size: '{context_size}'")
            logger.info(f"Waiting for {retry_delay_seconds} seconds before retrying...")
            await asyncio.sleep(retry_delay_seconds)
            
            current_payload = json.loads(json.dumps(base_payload))
            current_payload["web_search_options"]["search_context_size"] = context_size
            try:
                response = await client.post(perplexity_url, json=current_payload, headers=headers, timeout=90.0)
                response.raise_for_status()
                response_data = response.json()
                if response_data.get("choices") and response_data["choices"][0].get("message") and response_data["choices"][0]["message"].get("content"):
                    content_json_str = response_data["choices"][0]["message"]["content"]
                    list_research_data = json.loads(content_json_str)
                    if list_research_data.get("research") and isinstance(list_research_data["research"], list) and len(list_research_data["research"]) > 0:
                        validated_data = PerplexityResearchResponse(**list_research_data)
                        logger.info(f"Successfully fetched and validated {len(validated_data.research)} research items from Perplexity on attempt {attempt + 1}.")
                        return validated_data.research
                logger.warning(f"Perplexity Attempt {attempt + 1}: 'research' field missing, not a list, or empty.")
            except (httpx.HTTPStatusError, json.JSONDecodeError, ValidationError) as e:
                logger.error(f"Perplexity Attempt {attempt + 1} failed: {e}")
            except Exception as e:
                logger.error(f"Perplexity Attempt {attempt + 1}: An unexpected error: {e}")

    logger.error(f"Failed to fetch valid research data from Perplexity after {max_retries + 1} attempts.")
    return []

def check_url_exists_in_supabase(supabase_repo: SupabaseResearchRepository, article_url: str) -> bool:
    """Checks if an article URL already exists in the nw_research_reports table in Supabase."""
    if not article_url:
        return False # Cannot check an empty URL
    try:
        exists = supabase_repo.check_exists_by_url(article_url)
        logger.info(f"Existence check for URL '{article_url[:60]}...': Supabase returned {exists}")
        return exists
    except Exception as e:
        logger.error(f"Unexpected error during URL existence check for '{article_url}': {e}")
        return False # Treat errors as "does not exist"

async def run_processing_logic():
    """Main processing logic - matches run_integrated_pipeline from local script."""
    logger.info("--- Starting Research Report Processing ---")
    if not PERPLEXITY_API_KEY:
        logger.error("Perplexity API key not set. Cannot fetch initial research. Exiting.")
        return

    # Initialize Supabase repository
    try:
        supabase_repo = SupabaseResearchRepository()
        if not supabase_repo.test_connection():
            logger.error("Failed to connect to Supabase. Aborting processing.")
            return
    except ValueError as e:
        logger.error(f"Failed to initialize Supabase repository: {e}")
        return

    initial_research_items: List[ResearchItem] = await fetch_from_perplexity()
    if not initial_research_items:
        logger.error("No initial research items fetched from Perplexity. Pipeline cannot continue.")
        return
    logger.info(f"Fetched {len(initial_research_items)} initial items from Perplexity.")

    successful_posts = 0
    skipped_existing = 0
    crawler = None
    if CRAWL4AI_AVAILABLE:
        crawler = AsyncWebCrawler()
    else:
        logger.error("Crawl4AI not available, cannot fetch full content. Proceeding without full content for reports.")

    for i, item in enumerate(initial_research_items):
        logger.info(f"Processing report {i+1}/{len(initial_research_items)}: '{item.title[:60]}...' URL: {item.article_url}")
        
        # Check if article URL already exists in DB
        if item.article_url:
            exists = check_url_exists_in_supabase(supabase_repo, item.article_url)
            if exists:
                logger.info(f"Skipping already existing research report: '{item.title[:60]}...' (URL: {item.article_url})")
                skipped_existing += 1
                continue # Skip to the next item
        else:
            logger.warning(f"Item '{item.title[:60]}...' has no article_url. Cannot check existence or process fully. Skipping.")
            continue

        full_content_data = {"cleaned_content": "Error: Content fetching skipped or failed.", "related_links": []}
        if crawler and item.article_url:
            full_content_data = await fetch_full_content(item.article_url, crawler)
        
        title = item.title
        snippet = item.snippet
        content = full_content_data["cleaned_content"]
        take_away = item.take_away
        
        title_emb = await get_embedding(title, title="Research Title")
        snippet_emb = await get_embedding(snippet, title=title)
        content_emb = await get_chunked_averaged_embedding(content, title=title)
        take_away_emb = await get_embedding(take_away, title=title) # This is for Perplexity's take_away

        # Generate Gemini Takeaways and their embedding
        gemini_takeaways_text = None
        if content and not content.startswith("Error:"):
            gemini_takeaways_text = await generate_gemini_takeaways(content, title=title, google_api_key=GEMINI_API_KEY)
        
        gemini_takeaways_emb = None
        if gemini_takeaways_text:
            gemini_takeaways_emb = await get_embedding(gemini_takeaways_text, title=f"Gemini Takeaways for: {title}")

        combined_text_parts = [
            f"Title: {title}" if title else "",
            f"Snippet: {snippet}" if snippet else "",
            f"Content: {content[:CHUNK_SIZE*2]}..." if content else "", 
            f"Take Away: {take_away}" if take_away else "", # Perplexity's takeaway
            f"Gemini Takeaways: {gemini_takeaways_text}" if gemini_takeaways_text else "" # Gemini's generated takeaways
        ]
        combined_text = "\n\n".join(filter(None, combined_text_parts))
        combined_emb = await get_embedding(combined_text, title=title)

        parsed_pub_date = parse_publication_date(item.publication_date)
        payload = {
            "title": title,
            "consultancy_name": item.consultancy_name,
            "article_url": item.article_url,
            "snippet": snippet,
            "content": content,
            "take_away": take_away,
            "publication_date": parsed_pub_date,
            "related_links": full_content_data["related_links"],
            "title_embedding": title_emb,
            "snippet_embedding": snippet_emb,
            "content_embedding": content_emb,
            "take_away_embedding": take_away_emb, # Embedding for Perplexity's take_away
            "combined_embedding": combined_emb,
            "gemini_takeaways": gemini_takeaways_text,            # Store Gemini's takeaways
            "gemini_takeaways_embedding": gemini_takeaways_emb  # Store embedding for Gemini's takeaways
        }
        payload_cleaned = {k: v for k, v in payload.items() if v is not None}
        if insert_research_report_to_supabase(supabase_repo, payload_cleaned):
            successful_posts += 1

    logger.info("--- Research Report Processing Finished ---")
    logger.info(f"Successfully inserted {successful_posts} out of {len(initial_research_items)} research reports to Supabase.")
    logger.info(f"Skipped {skipped_existing} already existing reports.")

if __name__ == "__main__":
    missing_critical_lib = False
    if not PERPLEXITY_API_KEY:
        print("Error: PERPLEXITY_API_KEY is not set in your .env file. This script cannot run.")
        missing_critical_lib = True
    if not CRAWL4AI_AVAILABLE:
        print("Error: Crawl4AI library is not installed (pip install crawl4ai). Full content fetching will fail.")
        missing_critical_lib = True
        
    if not GEMINI_LIBRARY_AVAILABLE and GEMINI_API_KEY:
         print("Warning: Gemini library not found, but API key is set. Embeddings will be skipped. To install: pip install google-generativeai")
    elif not GEMINI_API_KEY and GEMINI_LIBRARY_AVAILABLE:
         print("Warning: Gemini library found, but GEMINI_API_KEY not set in .env. Embeddings will be skipped.")
    elif not GEMINI_API_KEY and not GEMINI_LIBRARY_AVAILABLE:
         print("Warning: Gemini library and API key are missing. Embeddings will be skipped.")

    if missing_critical_lib:
        exit(1)
        
    asyncio.run(run_processing_logic())