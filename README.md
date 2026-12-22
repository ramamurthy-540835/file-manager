# FutureGen Studio — File Manager

A team workspace on Cloud Run backed by a single GCS bucket:

- 📁 **Files** — upload, view, download (V4 signed URLs, streams straight from GCS); admin-only delete
- 📝 **Notes** — X-style feed: categories, project tags, file attachments, likes, threaded replies
- 📌 **Projects** — sidebar topics anyone can create; filter notes per project
- 🤖 **AI Chat** — conversational Gemini (Vertex AI, no API key) with private per-user history
- 👥 **Admin** — enroll/remove members (username + password, roles: user/admin)

All state (users, notes, topics, chats) lives as JSON in the same bucket — no database.

## Deploy (Cloud Build + Cloud Run)

```bash
PROJECT=your-project-id
REGION=us-central1
BUCKET=your-bucket-name

gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com iamcredentials.googleapis.com \
  aiplatform.googleapis.com --project=$PROJECT

gcloud storage buckets create gs://$BUCKET --project=$PROJECT \
  --location=$REGION --uniform-bucket-level-access

gcloud artifacts repositories create file-manager \
  --repository-format=docker --location=$REGION --project=$PROJECT

# Service account needs: object access, self-signing (signed URLs), Vertex AI
SA=$(gcloud projects describe $PROJECT --format='value(projectNumber)')-compute@developer.gserviceaccount.com
gcloud storage buckets add-iam-policy-binding gs://$BUCKET \
  --member=serviceAccount:$SA --role=roles/storage.objectAdmin
gcloud iam service-accounts add-iam-policy-binding $SA \
  --member=serviceAccount:$SA --role=roles/iam.serviceAccountTokenCreator --project=$PROJECT
gcloud projects add-iam-policy-binding $PROJECT \
  --member=serviceAccount:$SA --role=roles/aiplatform.user

gcloud builds submit --config=cloudbuild.yaml --project=$PROJECT .

gcloud run deploy file-manager \
  --image=$REGION-docker.pkg.dev/$PROJECT/file-manager/file-manager:latest \
  --region=$REGION --project=$PROJECT --allow-unauthenticated \
  --memory=512Mi --max-instances=2 \
  --set-env-vars=BUCKET_NAME=$BUCKET,ADMIN_USER=admin,ADMIN_PASSWORD=<pick-one>,SECRET_KEY=<random-hex>,GOOGLE_CLOUD_PROJECT=$PROJECT,GEMINI_MODEL=gemini-3-flash-preview
```

`--allow-unauthenticated` is safe here because the app has its own login;
every route except `/login` requires a signed-in member.

Sign in as `admin` / the `ADMIN_PASSWORD` you set, then enroll members in the Admin tab.
