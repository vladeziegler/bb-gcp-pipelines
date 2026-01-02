import os
import sys
import logging
from fastapi import FastAPI, BackgroundTasks, Request, HTTPException, status
from dotenv import load_dotenv
from google.auth.transport import requests
from google.oauth2 import id_token

# --- Path Setup ---
# Add the parent directory ('news') to the Python path to allow imports
# from sibling modules like post_scraped_articles_to_api.py and the individual scrapers.
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.abspath(os.path.join(current_dir, '..'))
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

# --- Environment Setup ---
# The dotenv_path is calculated relative to this file's parent directory.
# This assumes your .env file is at the root of the "Backbase" project.
project_root = os.path.abspath(os.path.join(parent_dir, '..', '..'))
dotenv_path = os.path.join(project_root, '.env')
load_dotenv(dotenv_path=dotenv_path)

# --- Logging Setup ---
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# --- OIDC Token Verification ---
# The email of the service account that is allowed to invoke this service.
ALLOWED_CALLER_SA = "news-scheduler@backbase-460408.iam.gserviceaccount.com"

def verify_oidc_token(req: Request):
    """
    Verifies the OIDC token from the Authorization header.
    This provides a secondary layer of security inside the container.
    """
    auth_header = req.headers.get("Authorization")
    if not auth_header or not auth_header.startswith("Bearer "):
        logger.error("Missing or invalid Authorization header.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid Authorization header.",
        )

    token = auth_header.split("Bearer ")[1]

    try:
        # Verify the token against Google's public keys.
        # The audience MUST match the --oidc-token-audience value we set on the scheduler.
        audience = "https://news-scraper-service-448368457944.us-central1.run.app"
        
        id_info = id_token.verify_oauth2_token(token, requests.Request(), audience=audience)
        
        # Check if the authenticated user is the allowed service account.
        if id_info.get("email") != ALLOWED_CALLER_SA:
            logger.error(f"Caller email {id_info.get('email')} is not authorized.")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Caller is not authorized.",
            )
        
        logger.info(f"Request successfully authenticated for caller: {id_info.get('email')}")

    except ValueError as e:
        logger.error(f"Token verification failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Token verification failed: {e}",
        )

# --- Import the main scraping function ---
# This import must happen AFTER the path setup.
from post_scraped_articles_to_api import orchestrate_scraping_and_posting
logger.info("Successfully imported scraping orchestration function.")

# --- FastAPI App ---
app = FastAPI(
    title="News Scraper Service",
    description="An API to trigger the news scraping and processing job.",
    version="1.0.0"
)

# --- Security Note ---
# The service is now publicly invocable (allUsers has invoker role).
# The verify_oidc_token function provides the actual security by ensuring
# that only requests with a valid token from our specific scheduler
# service account are processed.

# --- API Endpoints ---
@app.get("/health", status_code=status.HTTP_200_OK)
async def health_check():
    """Simple health check endpoint to confirm the service is running."""
    return {"status": "ok"}

@app.post("/run-scrape", status_code=status.HTTP_202_ACCEPTED)
async def trigger_scrape(request: Request, background_tasks: BackgroundTasks):
    """
    Triggers the news scraping process in the background.
    This endpoint is protected by an OIDC token check.
    """
    verify_oidc_token(request) # Verify the token before proceeding.
    logger.info("Scrape job triggered via /run-scrape endpoint.")

    # Run the main scraping function in the background
    background_tasks.add_task(orchestrate_scraping_and_posting)

    return {
        "status": "success",
        "message": "Scraping job started in the background.",
    }

if __name__ == "__main__":
    import uvicorn
    # This allows running the service locally for testing purposes.
    # Example: python Project_Metal/news/scraper_service/main.py
    logger.info("Starting Uvicorn server for local development.")
    uvicorn.run(app, host="0.0.0.0", port=8081) 