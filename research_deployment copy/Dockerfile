# Use a standard, slim Python base image
FROM mcr.microsoft.com/playwright/python:v1.52.0-jammy

# Set the working directory in the container
WORKDIR /app

# Copy the requirements file into the container
COPY requirements.txt .

# Install dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Install Playwright browsers and their dependencies
RUN playwright install --with-deps

# Copy the research service code
COPY ./research_service /app/research_service

# Define the command to run the processor
CMD ["python", "-u", "research_service/processor.py"] 