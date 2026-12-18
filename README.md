# Social Auto-Poster (Instagram + X)

Posts to Instagram and X every day at **8:00 AM IST** using GitHub Actions.
You fill folders for the month and push them. GitHub does the rest.

## 1. Add your posts

One folder per day, named `YYYY-MM-DD`. Instagram and X are separate:

```
X-Posts/
  2027-01-01/
    caption.txt      ← the post text (max 280 characters)
    1.jpg            ← 0–4 images (optional on X)
Instagram-Posts/
  2027-01-01/
    caption.txt      ← caption, hashtags etc. (max 2,200 characters)
    1.jpg            ← 1–10 images (2+ becomes a carousel)
    2.jpg
```

- Images are posted in file-name order (`1.jpg`, `2.jpg`, …).
- **Instagram images must be `.jpg`** (unless you use the S3 option below).
  Best size is 1080×1080 (square) or 1080×1350 (portrait).
- No folder for a date? Nothing is posted that day. That's fine.
- The `2027-01-01` folders here are samples. Replace them with your own.

Check all folders before pushing:
```bash
python3 poster.py --check
```

## 2. Switch Instagram to a Professional account (one-time, free)

The Instagram API can't post from a personal account.
In the Instagram app: **Settings → Account type and tools → Switch to professional account → Creator**.
Your posts, followers and handle stay the same.

## 3. Get Instagram API access (one-time)

1. Go to <https://developers.facebook.com/apps> → **Create app** → choose a **Business** type app.
2. Add the **Instagram** product → **API setup with Instagram login**.
3. Under **Generate access tokens**, click **Add account** and log in to *your* Instagram
   (you log in on Instagram's own page; the script never sees your password).
4. Copy the **access token** (long-lived, 60 days) and your **Instagram user ID** shown there.
5. Make sure the app has the `instagram_business_basic` and
   `instagram_business_content_publish` permissions.

While the app is in Development mode it can still post to your own account
(you're the app admin), so no app review is needed.

## 4. Get X API access (one-time)

X apps created on or after 1 Dec 2026 can only use **OAuth 2.0**, so this project signs in that way.

1. Go to <https://developer.x.com>, sign up, and create an app.
2. In the app → **User authentication settings**:
   - App permissions: **Read and write**
   - Type of app: **Web app, automated app or bot**
   - Callback URI / redirect URL: `http://127.0.0.1:8765/callback`
   - Website URL: your site
3. Under **Keys and tokens**, copy the **OAuth 2.0 Client ID** and **Client Secret**.
4. On your computer, log in once to get a refresh token:
   ```bash
   pip install -r requirements.txt
   python3 x_login.py
   ```
   It asks for the Client ID and Secret, opens X in your browser, and after you click
   **Authorize app** saves the token to `.x_refresh_token` (git-ignored, never printed).
5. Check your plan's posting limit in the developer portal; 30–31 posts a month with images needs to fit in it.

X gives out a new refresh token every time one is used and the old one stops working.
The daily workflow saves the new one back into the `X_REFRESH_TOKEN` secret by itself
(using `GH_PAT`). If X posting ever fails with "token refresh failed", run
`python3 x_login.py` again and re-set the secret.

## 5. Put it on GitHub

1. Create a new GitHub repository and push this folder to it.
2. Repo → **Settings → Secrets and variables → Actions → New repository secret**, add:

| Secret | Value |
|---|---|
| `X_CLIENT_ID` | X OAuth 2.0 Client ID |
| `X_CLIENT_SECRET` | X OAuth 2.0 Client Secret |
| `X_REFRESH_TOKEN` | contents of `.x_refresh_token` (or run `gh secret set X_REFRESH_TOKEN < .x_refresh_token`) |
| `IG_USER_ID` | Instagram user ID |
| `IG_ACCESS_TOKEN` | Instagram access token |
| `GH_PAT` | (for X and Instagram token refresh, see below) |

### Where Instagram gets the images from
Instagram downloads each image from a public link. Pick one:

- **Public repo (simplest, the default).** Images are served from `raw.githubusercontent.com`.
  Downside: anyone can see your upcoming posts in the repo.
- **Private repo + Amazon S3.** Add repository **variables**: `IMAGE_HOST` = `s3`, `S3_BUCKET`, `AWS_REGION`;
  and **secrets** `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` (an IAM user allowed to `s3:PutObject`/`s3:GetObject`
  on that bucket). Images are uploaded as JPEG with a 1-hour private link, and PNGs are converted automatically.
  Add an S3 lifecycle rule to delete `instagram-tmp/` after 1 day.

### Keep the tokens alive
Instagram tokens expire after 60 days. The **Refresh Instagram token** workflow renews it on
the 1st of each month. The daily workflow also saves X's new refresh token after each post.
Both need a `GH_PAT` secret: create a fine-grained token at
GitHub → Settings → Developer settings → Personal access tokens, scoped to this repo
with **Secrets: Read and write**.

## 6. Test it

Repo → **Actions → Daily social post → Run workflow**:
- tick **Dry run** first. It checks the folders and posts nothing.
- then run with a real date (e.g. a test folder) to post for real.

## How it runs

- Every day at 02:30 UTC (= 08:00 IST) it posts today's folders.
  GitHub can start scheduled jobs a few minutes late (occasionally 15–30 min at busy times).
- Each successful post is recorded in `posted.json`, so a re-run never double-posts.
  To re-post a day, delete its line from `posted.json`.
- If one platform fails, the other still posts. The run is marked failed (red) and
  GitHub emails you. Open the run log to see why.
- GitHub pauses scheduled workflows in repos with no commits for 60 days. Pushing
  each month's posts keeps it active.

## Run locally (optional)

```bash
pip install -r requirements.txt
python3 poster.py --check                  # validate all folders
python3 poster.py --dry-run --date 2027-01-01
```

A real local post (without `--dry-run`) uses up the X refresh token in GitHub. Afterwards run
`gh secret set X_REFRESH_TOKEN < .x_refresh_token` so GitHub has the new one.
