# Research Pipeline - GCP Cloud Run Job Deployment

This pipeline fetches research reports from Perplexity API, crawls full content, generates embeddings using Gemini, and inserts them into Supabase.

## Prerequisites

- Google Cloud SDK (`gcloud`) installed and authenticated
- Docker installed locally (for building images)
- Access to the GCP project: `backbase-460408`
- Supabase project with `nw_research_reports` table
- Perplexity API key

## Environment Variables

The following environment variables must be set in Cloud Run:

| Variable | Description |
|----------|-------------|
| `SUPABASE_URL` | Supabase project URL (e.g., `https://xxx.supabase.co`) |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase service role key for full DB access |
| `GOOGLE_API_KEY` | Google/Gemini API key for embedding generation |
| `PERPLEXITY_API_KEY` | Perplexity API key for research fetching |

## Deployment Steps

### 1. Set GCP Project

```bash
gcloud config set project backbase-460408
```

### 2. Build the Docker Image

From the `research_deployment copy` directory:

```bash
cd /Users/vladimirdeziegler/Backbase/Project_Metal/newsletter_GCP_pipelines/research_deployment\ copy

# Build the image
docker build -t research-pipeline-job .
```

### 3. Tag the Image for Artifact Registry

```bash
# Tag for GCP Artifact Registry
docker tag research-pipeline-job us-central1-docker.pkg.dev/backbase-460408/cloud-run-source-deploy/research-pipeline-job:latest
```

### 4. Push to Artifact Registry

```bash
# Authenticate Docker with GCP
gcloud auth configure-docker us-central1-docker.pkg.dev

# Push the image
docker push us-central1-docker.pkg.dev/backbase-460408/cloud-run-source-deploy/research-pipeline-job:latest
```

### 5. Create the Cloud Run Job

```bash
gcloud run jobs create research-pipeline-job \
  --image=us-central1-docker.pkg.dev/backbase-460408/cloud-run-source-deploy/research-pipeline-job:latest \
  --region=us-central1 \
  --memory=2Gi \
  --cpu=1 \
  --task-timeout=30m \
  --max-retries=1 \
  --set-env-vars="SUPABASE_URL=YOUR_SUPABASE_URL" \
  --set-env-vars="SUPABASE_SERVICE_ROLE_KEY=YOUR_SERVICE_ROLE_KEY" \
  --set-env-vars="GOOGLE_API_KEY=YOUR_GOOGLE_API_KEY" \
  --set-env-vars="PERPLEXITY_API_KEY=YOUR_PERPLEXITY_API_KEY"
```

> **Note:** Replace the placeholder values with actual credentials.

### 6. Create Cloud Scheduler Job (Sunday 12:00 PM UTC)

```bash
# Create a service account for the scheduler (if not exists)
gcloud iam service-accounts create research-scheduler \
  --display-name="Research Pipeline Scheduler"

# Grant the service account permission to invoke Cloud Run Jobs
gcloud projects add-iam-policy-binding backbase-460408 \
  --member="serviceAccount:research-scheduler@backbase-460408.iam.gserviceaccount.com" \
  --role="roles/run.invoker"

# Create the scheduler job to run every Sunday at 12:00 PM UTC
gcloud scheduler jobs create http research-pipeline-weekly \
  --location=us-central1 \
  --schedule="0 12 * * 0" \
  --time-zone="UTC" \
  --uri="https://us-central1-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/backbase-460408/jobs/research-pipeline-job:run" \
  --http-method=POST \
  --oauth-service-account-email="research-scheduler@backbase-460408.iam.gserviceaccount.com"
```

**Schedule breakdown:** `0 12 * * 0`
- `0` - Minute 0
- `12` - Hour 12 (noon)
- `*` - Any day of month
- `*` - Any month
- `0` - Sunday (0 = Sunday, 1 = Monday, etc.)

## Manual Execution

To run the job manually:

```bash
gcloud run jobs execute research-pipeline-job --region=us-central1
```

## Monitoring

### View Job Executions

```bash
gcloud run jobs executions list --job=research-pipeline-job --region=us-central1
```

### View Logs

```bash
gcloud run jobs executions logs research-pipeline-job --region=us-central1
```

Or view in Cloud Console:
- Go to [Cloud Run Jobs](https://console.cloud.google.com/run/jobs)
- Select `research-pipeline-job`
- Click on an execution to view logs

## Updating the Job

After making code changes:

```bash
# Rebuild
docker build -t research-pipeline-job .

# Tag
docker tag research-pipeline-job us-central1-docker.pkg.dev/backbase-460408/cloud-run-source-deploy/research-pipeline-job:latest

# Push
docker push us-central1-docker.pkg.dev/backbase-460408/cloud-run-source-deploy/research-pipeline-job:latest

# Update the job to use the new image
gcloud run jobs update research-pipeline-job \
  --image=us-central1-docker.pkg.dev/backbase-460408/cloud-run-source-deploy/research-pipeline-job:latest \
  --region=us-central1
```

## Troubleshooting

### Job Times Out
Increase the timeout:
```bash
gcloud run jobs update research-pipeline-job --task-timeout=60m --region=us-central1
```

### Out of Memory
Increase memory allocation:
```bash
gcloud run jobs update research-pipeline-job --memory=4Gi --region=us-central1
```

### Perplexity API Errors
Check if the API key is valid and the rate limits haven't been exceeded.

### Crawl4AI Fails
Some websites may block crawlers. Check the logs for specific URLs that fail.

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│  Cloud Scheduler (Sunday 12:00 PM UTC)                              │
│  "0 12 * * 0"                                                       │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ HTTP POST (OAuth2)
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│  Cloud Run Job: research-pipeline-job                               │
│  - Runs processor.py                                                │
│  - Memory: 2Gi, CPU: 1, Timeout: 30m                                │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│  1. Perplexity API                                                  │
│  - Fetch up to 10 research items about banking/fintech tech impact  │
│  - Returns: title, snippet, take_away, article_url,                 │
│             consultancy_name, publication_date                      │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│  2. Supabase (Check existence)                                      │
│  - Check if article_url already exists in nw_research_reports       │
│  - Skip if already processed                                        │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│  3. Crawl4AI                                                        │
│  - Fetch full article content from article_url                      │
│  - Extract markdown and related links                               │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│  4. Gemini API                                                      │
│  - Generate embeddings (title, snippet, content, take_away,         │
│    combined, gemini_takeaways)                                      │
│  - Generate AI takeaways from full content                          │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│  5. Supabase (Insert)                                               │
│  - Insert research report with all embeddings                       │
│  - Table: nw_research_reports                                       │
└─────────────────────────────────────────────────────────────────────┘
```

## Files Overview

| File | Description |
|------|-------------|
| `research_service/processor.py` | Main processing logic |
| `research_service/supabase_research_client.py` | Supabase database operations |
| `research_service/main.py` | FastAPI endpoints (optional, for HTTP trigger) |
| `Dockerfile` | Container build configuration |
| `requirements.txt` | Python dependencies |

## Database Schema

The `nw_research_reports` table in Supabase:

| Column | Type | Description |
|--------|------|-------------|
| id | integer | Auto-generated primary key |
| title | varchar(500) | Report title |
| consultancy_name | varchar(100) | Source consultancy |
| article_url | varchar(1000) | Original article URL |
| snippet | text | Short summary |
| content | text | Full crawled content |
| take_away | text | Perplexity's takeaway |
| publication_date | date | Publication date |
| scraped_at | timestamp | Processing timestamp (default: now()) |
| related_links | text[] | Links extracted from content |
| title_embedding | vector | Embedding for title |
| snippet_embedding | vector | Embedding for snippet |
| content_embedding | vector | Embedding for content |
| take_away_embedding | vector | Embedding for Perplexity takeaway |
| combined_embedding | vector | Combined text embedding |
| gemini_takeaways | text | AI-generated takeaways |
| gemini_takeaways_embedding | vector | Embedding for AI takeaways |

