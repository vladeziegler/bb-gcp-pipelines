# 1. Start from the official, pre-built Playwright image from Microsoft.
# This image already contains Python, all necessary system dependencies, and all browsers.
# Using a specific version tag ensures our build is reproducible and stable.
FROM mcr.microsoft.com/playwright/python:v1.53.0-jammy

# 2. Set the application's working directory.
WORKDIR /app

# 3. Copy just the requirements file to leverage Docker's layer caching.
COPY requirements.txt .

# 4. Install our specific Python application's dependencies.
RUN pip install --no-cache-dir -r requirements.txt

# 5. Copy the rest of our application's source code into the container.
COPY . .

# 6. Expose the port that our FastAPI application will run on.
EXPOSE 8080

# 7. Define the command to run the application when the container starts.
# This CMD is for running the script directly as a Job.
CMD ["python", "post_scraped_articles_to_api.py"] 