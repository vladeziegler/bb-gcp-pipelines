#!/usr/bin/env python3
"""
Supabase Research Client - Direct database operations for research reports.

This module provides a repository class for inserting research reports
directly into Supabase, bypassing the intermediate API layer.
"""

import os
import logging
from typing import Optional, Dict, Any, List
from datetime import datetime
from dotenv import load_dotenv
from supabase import create_client, Client

# --- Load .env file ---
# Script: .../Project_Metal/newsletter_GCP_pipelines/research_deployment copy/research_service/supabase_research_client.py
# .env:   .../Project_Metal/.env
# Path: script_dir (research_service) -> research_deployment copy -> newsletter_GCP_pipelines -> Project_Metal
script_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(os.path.dirname(os.path.dirname(script_dir)))  # Go up 3 levels to Project_Metal
env_path = os.path.join(project_root, '.env')
load_dotenv(dotenv_path=env_path)

logger = logging.getLogger(__name__)

# Configuration from environment variables
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

# Table name in Supabase (uses nw_ prefix)
RESEARCH_REPORTS_TABLE = "nw_research_reports"


class SupabaseResearchRepository:
    """Repository for research report database operations in Supabase."""
    
    def __init__(self, supabase_url: Optional[str] = None, service_role_key: Optional[str] = None):
        """
        Initialize the Supabase client.
        
        Args:
            supabase_url: Supabase project URL (defaults to env var)
            service_role_key: Supabase service role key (defaults to env var)
        """
        self.supabase_url = supabase_url or SUPABASE_URL
        self.service_role_key = service_role_key or SUPABASE_SERVICE_ROLE_KEY
        
        if not self.supabase_url or not self.service_role_key:
            raise ValueError(
                "Missing SUPABASE_URL or SUPABASE_SERVICE_ROLE_KEY. "
                "Please set these environment variables or pass them to the constructor."
            )
        
        self.client: Client = create_client(self.supabase_url, self.service_role_key)
        logger.info("✅ Supabase Research Repository initialized")
    
    def check_exists_by_url(self, article_url: str) -> bool:
        """
        Check if a research report with the given article_url already exists.
        
        Args:
            article_url: The article URL to check
            
        Returns:
            True if report exists, False otherwise
        """
        if not article_url:
            return False
        try:
            result = (
                self.client
                .table(RESEARCH_REPORTS_TABLE)
                .select("id")
                .eq("article_url", article_url)
                .limit(1)
                .execute()
            )
            exists = len(result.data) > 0
            if exists:
                logger.debug(f"Research report already exists: {article_url[:60]}...")
            return exists
        except Exception as e:
            logger.error(f"Error checking research report existence for URL {article_url[:60]}...: {e}")
            return False
    
    def insert_research_report(self, report_data: Dict[str, Any]) -> Optional[int]:
        """
        Insert a new research report into the database.
        
        Args:
            report_data: Dictionary with report fields matching the nw_research_reports schema
            
        Returns:
            The ID of the inserted report, or None on failure
        """
        try:
            # Map the report data to the database schema
            db_record = self._prepare_report_record(report_data)
            
            result = (
                self.client
                .table(RESEARCH_REPORTS_TABLE)
                .insert(db_record)
                .execute()
            )
            
            if result.data and len(result.data) > 0:
                report_id = result.data[0].get("id")
                logger.info(f"✅ Inserted research report ID {report_id}: {report_data.get('title', 'N/A')[:60]}...")
                return report_id
            else:
                logger.warning(f"Insert returned no data for report: {report_data.get('title', 'N/A')[:60]}...")
                return None
                
        except Exception as e:
            logger.error(f"Error inserting research report '{report_data.get('title', 'N/A')[:60]}...': {e}")
            return None
    
    def _prepare_report_record(self, report_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Prepare a research report record for database insertion.
        
        Maps the incoming report data to the nw_research_reports table schema.
        
        Args:
            report_data: Raw report data from the processor
            
        Returns:
            Dictionary ready for database insertion
        """
        # Handle publication_date - convert ISO string to date format if needed
        publication_date = report_data.get("publication_date")
        if publication_date and isinstance(publication_date, str):
            # Extract just the date part if it's a full ISO timestamp
            if "T" in publication_date:
                publication_date = publication_date.split("T")[0]
        
        return {
            "title": report_data.get("title"),
            "consultancy_name": report_data.get("consultancy_name"),
            "article_url": report_data.get("article_url"),
            "snippet": report_data.get("snippet"),
            "content": report_data.get("content"),
            "take_away": report_data.get("take_away"),
            "publication_date": publication_date,
            "related_links": report_data.get("related_links"),
            "title_embedding": report_data.get("title_embedding"),
            "snippet_embedding": report_data.get("snippet_embedding"),
            "content_embedding": report_data.get("content_embedding"),
            "take_away_embedding": report_data.get("take_away_embedding"),
            "combined_embedding": report_data.get("combined_embedding"),
            "gemini_takeaways": report_data.get("gemini_takeaways"),
            "gemini_takeaways_embedding": report_data.get("gemini_takeaways_embedding"),
            # scraped_at defaults to now() in the database
        }
    
    def test_connection(self) -> bool:
        """
        Test the Supabase connection.
        
        Returns:
            True if connection is successful, False otherwise
        """
        try:
            result = (
                self.client
                .table(RESEARCH_REPORTS_TABLE)
                .select("id")
                .limit(1)
                .execute()
            )
            logger.info("✅ Supabase connection test successful")
            return True
        except Exception as e:
            logger.error(f"❌ Supabase connection test failed: {e}")
            return False

