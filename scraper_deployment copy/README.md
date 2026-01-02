# News Scraper Pipeline - GCP Cloud Run Job Deployment

This pipeline scrapes fintech news articles from multiple sources, generates embeddings using Gemini, and inserts them into Supabase.

## Prerequisites

- Google Cloud SDK (`gcloud`) installed and authenticated
- Docker installed locally (for building images)
- Access to the GCP project: `backbase-460408`
- Supabase project with `nw_articles` table

## Environment Variables

The following environment variables must be set in Cloud Run:

| Variable | Description |
|----------|-------------|
| `SUPABASE_URL` | Supabase project URL (e.g., `https://xxx.supabase.co`) |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase service role key for full DB access |
| `GOOGLE_API_KEY` | Google/Gemini API key for embedding generation |
| `NEWS_SCRAPER_CUTOFF_DAYS` | (Optional) Number of days to look back for articles (default: 7) |

## Deployment Steps

### 1. Set GCP Project

```bash
gcloud config set project backbase-460408
```

### 2. Build the Docker Image

From the `scraper_deployment copy` directory:

```bash
cd /Users/vladimirdeziegler/Backbase/Project_Metal/newsletter_GCP_pipelines/scraper_deployment\ copy

# Build the image
docker build -t news-scraper-job .
```

### 3. Tag the Image for Artifact Registry

```bash
# Tag for GCP Artifact Registry
docker tag news-scraper-job us-central1-docker.pkg.dev/backbase-460408/cloud-run-source-deploy/news-scraper-job:latest
```

### 4. Push to Artifact Registry

```bash
# Authenticate Docker with GCP
gcloud auth configure-docker us-central1-docker.pkg.dev

# Push the image
docker push us-central1-docker.pkg.dev/backbase-460408/cloud-run-source-deploy/news-scraper-job:latest
```

### 5. Create the Cloud Run Job

```bash
gcloud run jobs create news-scraper-job \
  --image=us-central1-docker.pkg.dev/backbase-460408/cloud-run-source-deploy/news-scraper-job:latest \
  --region=us-central1 \
  --memory=2Gi \
  --cpu=1 \
  --task-timeout=30m \
  --max-retries=1 \
  --set-env-vars="SUPABASE_URL=YOUR_SUPABASE_URL" \
  --set-env-vars="SUPABASE_SERVICE_ROLE_KEY=YOUR_SERVICE_ROLE_KEY" \
  --set-env-vars="GOOGLE_API_KEY=YOUR_GOOGLE_API_KEY" \
  --set-env-vars="NEWS_SCRAPER_CUTOFF_DAYS=7"
```

> **Note:** Replace `YOUR_SUPABASE_URL`, `YOUR_SERVICE_ROLE_KEY`, and `YOUR_GOOGLE_API_KEY` with actual values.

### 6. Create Cloud Scheduler Job (Sunday 12:00 PM UTC)

```bash
# Create a service account for the scheduler (if not exists)
gcloud iam service-accounts create news-scheduler \
  --display-name="News Scraper Scheduler"

# Grant the service account permission to invoke Cloud Run Jobs
gcloud projects add-iam-policy-binding backbase-460408 \
  --member="serviceAccount:news-scheduler@backbase-460408.iam.gserviceaccount.com" \
  --role="roles/run.invoker"

# Create the scheduler job to run every Sunday at 12:00 PM UTC
gcloud scheduler jobs create http news-scraper-weekly \
  --location=us-central1 \
  --schedule="0 12 * * 0" \
  --time-zone="UTC" \
  --uri="https://us-central1-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/backbase-460408/jobs/news-scraper-job:run" \
  --http-method=POST \
  --oauth-service-account-email="news-scheduler@backbase-460408.iam.gserviceaccount.com"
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
gcloud run jobs execute news-scraper-job --region=us-central1
```

## Monitoring

### View Job Executions

```bash
gcloud run jobs executions list --job=news-scraper-job --region=us-central1
```

### View Logs

```bash
gcloud run jobs executions logs news-scraper-job --region=us-central1
```

Or view in Cloud Console:
- Go to [Cloud Run Jobs](https://console.cloud.google.com/run/jobs)
- Select `news-scraper-job`
- Click on an execution to view logs

## Updating the Job

After making code changes:

```bash
# Rebuild
docker build -t news-scraper-job .

# Tag
docker tag news-scraper-job us-central1-docker.pkg.dev/backbase-460408/cloud-run-source-deploy/news-scraper-job:latest

# Push
docker push us-central1-docker.pkg.dev/backbase-460408/cloud-run-source-deploy/news-scraper-job:latest

# Update the job to use the new image
gcloud run jobs update news-scraper-job \
  --image=us-central1-docker.pkg.dev/backbase-460408/cloud-run-source-deploy/news-scraper-job:latest \
  --region=us-central1
```

## Troubleshooting

### Job Times Out
Increase the timeout:
```bash
gcloud run jobs update news-scraper-job --task-timeout=60m --region=us-central1
```

### Out of Memory
Increase memory allocation:
```bash
gcloud run jobs update news-scraper-job --memory=4Gi --region=us-central1
```

### Scheduler Not Triggering
Check scheduler job status:
```bash
gcloud scheduler jobs describe news-scraper-weekly --location=us-central1
```

### Environment Variables Not Loading
Verify env vars are set:
```bash
gcloud run jobs describe news-scraper-job --region=us-central1 --format="yaml(spec.template.spec.containers[0].env)"
```

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│  Cloud Scheduler (Sunday 12:00 PM UTC)                              │
│  "0 12 * * 0"                                                       │
└──────────────────────────────┬──────────────────────────────────────┘
                               │ HTTP POST (OAuth2)
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│  Cloud Run Job: news-scraper-job                                    │
│  - Runs post_scraped_articles_to_api.py                             │
│  - Memory: 2Gi, CPU: 1, Timeout: 30m                                │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│  Scrapers (7 sources)                                               │
│  - FintechBluePrint                                                 │
│  - FintechBusinessWeekly                                            │
│  - FintechUnderTheHood                                              │
│  - FintechBrainfood                                                 │
│  - ThisWeekInFintech                                                │
│  - ConnectingTheDots                                                │
│  - FintechWrapUp                                                    │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│  Gemini API                                                         │
│  - Generate embeddings (title, snippet, content, combined)          │
└──────────────────────────────┬──────────────────────────────────────┘
                               │
                               ▼
┌─────────────────────────────────────────────────────────────────────┐
│  Supabase (nw_articles table)                                       │
│  - Insert articles with embeddings                                  │
│  - Duplicate detection by URL                                       │
└─────────────────────────────────────────────────────────────────────┘
```

## Files Overview

| File | Description |
|------|-------------|
| `post_scraped_articles_to_api.py` | Main orchestration script |
| `supabase_articles_client.py` | Supabase database operations |
| `Fintech*.py` | Individual scraper modules |
| `Dockerfile` | Container build configuration |
| `requirements.txt` | Python dependencies |

