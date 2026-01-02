#!/usr/bin/env python3
"""
Supabase Articles Client - Direct database operations for news articles.

This module provides a repository class for inserting scraped articles
directly into Supabase, bypassing the intermediate API layer.
"""

import os
import logging
from typing import Optional, Dict, Any, List
from datetime import datetime
from dotenv import load_dotenv
from supabase import create_client, Client

# --- Load .env file ---
# Script: .../Project_Metal/newsletter_GCP_pipelines/scraper_deployment copy/supabase_articles_client.py
# .env:   .../Project_Metal/.env
# Path: script_dir (scraper_deployment copy) -> newsletter_GCP_pipelines -> Project_Metal
script_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(os.path.dirname(script_dir))  # Go up 2 levels to Project_Metal
env_path = os.path.join(project_root, '.env')
load_dotenv(dotenv_path=env_path)

logger = logging.getLogger(__name__)

# Configuration from environment variables
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

# Table name in Supabase (uses nw_ prefix)
ARTICLES_TABLE = "nw_articles"


class SupabaseArticlesRepository:
    """Repository for article database operations in Supabase."""
    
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
        logger.info("✅ Supabase Articles Repository initialized")
    
    def check_article_exists_by_url(self, url: str) -> bool:
        """
        Check if an article with the given URL already exists.
        
        Args:
            url: The article URL to check
            
        Returns:
            True if article exists, False otherwise
        """
        try:
            result = (
                self.client
                .table(ARTICLES_TABLE)
                .select("id")
                .eq("url", url)
                .limit(1)
                .execute()
            )
            exists = len(result.data) > 0
            if exists:
                logger.debug(f"Article already exists: {url[:60]}...")
            return exists
        except Exception as e:
            logger.error(f"Error checking article existence for URL {url[:60]}...: {e}")
            return False
    
    def insert_article(self, article_data: Dict[str, Any]) -> Optional[int]:
        """
        Insert a new article into the database.
        
        Args:
            article_data: Dictionary with article fields matching the nw_articles schema
            
        Returns:
            The ID of the inserted article, or None on failure
        """
        try:
            # Map the article data to the database schema
            db_record = self._prepare_article_record(article_data)
            
            result = (
                self.client
                .table(ARTICLES_TABLE)
                .insert(db_record)
                .execute()
            )
            
            if result.data and len(result.data) > 0:
                article_id = result.data[0].get("id")
                logger.info(f"✅ Inserted article ID {article_id}: {article_data.get('title', 'N/A')[:60]}...")
                return article_id
            else:
                logger.warning(f"Insert returned no data for article: {article_data.get('title', 'N/A')[:60]}...")
                return None
                
        except Exception as e:
            logger.error(f"Error inserting article '{article_data.get('title', 'N/A')[:60]}...': {e}")
            return None
    
    def upsert_article(self, article_data: Dict[str, Any]) -> Optional[int]:
        """
        Insert an article, checking for duplicates first by URL.
        
        If an article with the same URL exists, skip insertion.
        Otherwise, insert a new article.
        
        Args:
            article_data: Dictionary with article fields matching the nw_articles schema
            
        Returns:
            The ID of the inserted article, or None if duplicate/failure
        """
        try:
            # Map the article data to the database schema
            db_record = self._prepare_article_record(article_data)
            url = db_record.get("url")
            
            # Check if article already exists by URL
            if url and self.check_article_exists_by_url(url):
                logger.info(f"⏭️ Skipping duplicate article (URL exists): {article_data.get('title', 'N/A')[:60]}...")
                return -1  # Return -1 to indicate skipped (not a failure)
            
            # Insert new article
            result = (
                self.client
                .table(ARTICLES_TABLE)
                .insert(db_record)
                .execute()
            )
            
            if result.data and len(result.data) > 0:
                article_id = result.data[0].get("id")
                logger.info(f"✅ Inserted article ID {article_id}: {article_data.get('title', 'N/A')[:60]}...")
                return article_id
            else:
                logger.warning(f"Insert returned no data for article: {article_data.get('title', 'N/A')[:60]}...")
                return None
                
        except Exception as e:
            logger.error(f"Error inserting article '{article_data.get('title', 'N/A')[:60]}...': {e}")
            return None
    
    def _prepare_article_record(self, article_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Prepare an article record for database insertion.
        
        Maps the incoming article data to the nw_articles table schema.
        
        Args:
            article_data: Raw article data from the scraper
            
        Returns:
            Dictionary ready for database insertion
        """
        return {
            "title": article_data.get("title"),
            "source": article_data.get("source"),
            "url": article_data.get("url"),
            "snippet": article_data.get("snippet"),
            "content": article_data.get("content"),
            "published_at": article_data.get("published_at"),
            "embedding": article_data.get("embedding"),
            "title_embedding": article_data.get("title_embedding"),
            "snippet_embedding": article_data.get("snippet_embedding"),
            "content_embedding": article_data.get("content_embedding"),
            "article_type": article_data.get("article_type"),
            "coverage_area": article_data.get("coverage_area"),
            # related_urls defaults to '[]' in the database
            # scraped_at defaults to now() in the database
        }
    
    def bulk_upsert_articles(self, articles: List[Dict[str, Any]]) -> Dict[str, int]:
        """
        Bulk upsert multiple articles.
        
        Args:
            articles: List of article dictionaries
            
        Returns:
            Dictionary with 'success_count' and 'failure_count'
        """
        success_count = 0
        failure_count = 0
        
        for article in articles:
            result = self.upsert_article(article)
            if result is not None:
                success_count += 1
            else:
                failure_count += 1
        
        logger.info(f"📊 Bulk upsert complete: {success_count} successful, {failure_count} failed")
        return {"success_count": success_count, "failure_count": failure_count}
    
    def test_connection(self) -> bool:
        """
        Test the Supabase connection.
        
        Returns:
            True if connection is successful, False otherwise
        """
        try:
            result = (
                self.client
                .table(ARTICLES_TABLE)
                .select("id")
                .limit(1)
                .execute()
            )
            logger.info("✅ Supabase connection test successful")
            return True
        except Exception as e:
            logger.error(f"❌ Supabase connection test failed: {e}")
            return False

