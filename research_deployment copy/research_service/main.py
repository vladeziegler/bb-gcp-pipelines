from fastapi import FastAPI, BackgroundTasks, HTTPException
import logging
from .processor import run_processing_logic

app = FastAPI(title="Research Pipeline Service")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@app.post("/run-research-pipeline", status_code=202)
async def trigger_job(background_tasks: BackgroundTasks):
    """
    Triggers the research pipeline to run in the background.
    """
    logger.info("Received request to run the research pipeline.")
    background_tasks.add_task(run_processing_logic)
    return {"message": "Research pipeline started in the background."} 