import asyncio
import json

try:
    import google.generativeai as genai
    GEMINI_LIBRARY_AVAILABLE = True
except ImportError:
    GEMINI_LIBRARY_AVAILABLE = False
    print("WARNING: Google Generative AI library not available. Snippet generation will be skipped. Install with: pip install google-generativeai")

GEMINI_MODEL_NAME = "gemini-2.0-flash-lite"
async def generate_gemini_snippet(title: str, content: str, google_api_key: str) -> str:
    """
    Generates a snippet using Gemini, focusing on title relevance.
    This is the centralized function for all scrapers.
    """
    if not content or not title:
        return "N/A (No content/title for snippet)"

    if not GEMINI_LIBRARY_AVAILABLE:
        # This warning is now printed at import time of this module
        return "Snippet generation failed: Missing Google Generative AI library."

    if not google_api_key or google_api_key == "YOUR_API_KEY_HERE": # Added basic check
        print("    [SNIPPET_GENERATOR] No Google API Key was provided or it's a placeholder. Cannot generate snippet.")
        return "Snippet generation failed: API key not provided or invalid."

    try:
        # Configure the API key each time; it's lightweight and ensures the correct key is used if called multiple times with different keys (though not the current use case).
        genai.configure(api_key=google_api_key)
        model = genai.GenerativeModel(model_name="gemini-2.0-flash-lite")
        
        # Use the first 8000 characters of content to stay within typical context limits and manage costs/performance.
        content_preview = content[:12000]

        prompt = f"""Analyze the following fintech article title and its content.
Your task is to generate a comprehensive, engaging 4-5 sentences summary of the article, that includes its key takeaways and most important details.
This MUST summarize specifically the information in the content that directly ties back relevant to the article's title.
Disregard any parts of the content that do not directly relate to the topics mentioned in the title (e.g., generic introductions, author bios, unrelated news, boilerplate text, calls to subscribe or share).

Article Title: "{title}"

Article Content (first ~12000 chars):
"{content_preview}"

Concise Summary (relevant to the title):"""
        
        # print(f"    [SNIPPET_GENERATOR] Generating Gemini snippet for: {title[:30]}...") # Optional: for verbose logging
        response = await model.generate_content_async(prompt)
        snippet = response.text.strip()
        
        if snippet and len(snippet) > 10: # Basic check for a meaningful response
            # print(f"    [SNIPPET_GENERATOR] Gemini Generated: {snippet[:50]}...") # Optional: for verbose logging
            return snippet
        else:
            print(f"    [SNIPPET_GENERATOR] Gemini returned empty/short or malformed response for '{title[:30]}...'. Response: '{snippet}'")
            return "Snippet generation failed: LLM returned invalid response."
            
    except Exception as e:
        error_message = f"Snippet generation failed: Gemini API error: {str(e)}"
        print(f"    [SNIPPET_GENERATOR] Gemini API error for '{title[:30]}...': {e}")
        # Check for specific block reason if available (newly added error detail)
        if hasattr(e, 'blocked') and e.blocked:
            block_reason = getattr(e, 'prompt_feedback_block_reason', 'Unknown')
            safety_ratings_str = ""
            if hasattr(e, 'prompt_feedback') and hasattr(e.prompt_feedback, 'safety_ratings'):
                safety_ratings_str = ", ".join([f"{rating.category}: {rating.probability}" for rating in e.prompt_feedback.safety_ratings])
            
            print(f"    [SNIPPET_GENERATOR] Gemini content generation was blocked. Reason: {block_reason}. Safety Ratings: [{safety_ratings_str}]")
            error_message = f"Snippet generation failed: Content blocked by API (Reason: {block_reason})."
        return error_message

# if __name__ == '__main__':
#     asyncio.run(test_snippet())

async def categorize_article_with_gemini(title: str, content: str, google_api_key: str) -> dict:
    """
    Generates article_type and coverage_area using Gemini.
    """
    default_response = {"article_type": "N/A", "coverage_area": "N/A"}
    if not content or not title:
        print("    [CATEGORIZER] No content/title for categorization.")
        return default_response

    if not GEMINI_LIBRARY_AVAILABLE:
        # This warning is printed at import time
        return default_response

    if not google_api_key or google_api_key == "YOUR_API_KEY_HERE":
        print("    [CATEGORIZER] No Google API Key was provided or it's a placeholder. Cannot categorize article.")
        return default_response

    try:
        genai.configure(api_key=google_api_key)
        model = genai.GenerativeModel(model_name="gemini-2.0-flash-lite") # Using the same model as snippets for consistency
        
        content_preview = content[:12000] # Consistent with snippet generator

        prompt = f"""Analyze the following fintech article title and its content.
Your task is to determine the 'article_type' and 'coverage_area'.

Article Title: "{title}"

Article Content (first ~12000 chars):
"{content_preview}"

Instructions:
1.  Determine the 'article_type'. It must be one of the following:
    - company (article is primarily about a specific company or companies, their products, performance, or announcements)
    - industry (article is about broader trends, analysis, news, or regulations affecting the fintech industry or a segment of it)
    - technology (article focuses on a specific technology, its application, development, or impact within fintech, e.g., AI, blockchain, APIs)
2.  Determine the 'coverage_area'. It must be one of the following:
    - Global (applies to multiple continents or is not specific to a region)
    - Europe
    - Middle East
    - Africa
    - North America
    - Asia
    If the area is not explicitly mentioned or inferable, default to 'Global'.

Provide your answer strictly in JSON format with two keys: "article_type" and "coverage_area".
Example:
{{
  "article_type": "industry",
  "coverage_area": "North America"
}}

JSON Response:"""
        
        # print(f"    [CATEGORIZER] Generating categories for: {title[:30]}...") # Optional: for verbose logging
        response = await model.generate_content_async(prompt)
        
        # Attempt to parse the JSON response
        try:
            # Gemini might sometimes wrap the JSON in ```json ... ```
            cleaned_response_text = response.text.strip()
            if cleaned_response_text.startswith("```json"):
                cleaned_response_text = cleaned_response_text[7:]
            if cleaned_response_text.endswith("```"):
                cleaned_response_text = cleaned_response_text[:-3]
            
            categories = json.loads(cleaned_response_text.strip())
            
            # Validate keys and values
            valid_types = ["company", "industry", "technology", "N/A"]
            valid_areas = ["Global", "Europe", "Middle East", "Africa", "North America", "Asia", "N/A"]
            
            if isinstance(categories, dict) and \
               "article_type" in categories and categories["article_type"] in valid_types and \
               "coverage_area" in categories and categories["coverage_area"] in valid_areas:
                # print(f"    [CATEGORIZER] Categories Generated: {categories}") # Optional: for verbose logging
                return categories
            else:
                print(f"    [CATEGORIZER] Gemini returned invalid JSON structure or values for '{title[:30]}...'. Response: '{response.text.strip()}'")
                return default_response
        except json.JSONDecodeError:
            print(f"    [CATEGORIZER] Gemini returned non-JSON response for '{title[:30]}...'. Response: '{response.text.strip()}'")
            return default_response
            
    except Exception as e:
        error_message_detail = f"Categorization failed: Gemini API error: {str(e)}"
        print(f"    [CATEGORIZER] Gemini API error for '{title[:30]}...': {e}")
        if hasattr(e, 'blocked') and e.blocked:
            block_reason = getattr(e, 'prompt_feedback_block_reason', 'Unknown')
            safety_ratings_str = ""
            if hasattr(e, 'prompt_feedback') and hasattr(e.prompt_feedback, 'safety_ratings'):
                safety_ratings_str = ", ".join([f"{rating.category}: {rating.probability}" for rating in e.prompt_feedback.safety_ratings])
            
            print(f"    [CATEGORIZER] Gemini content generation was blocked. Reason: {block_reason}. Safety Ratings: [{safety_ratings_str}]")
            # error_message_detail remains the more generic "Categorization failed..."
        return default_response # Return default on error
