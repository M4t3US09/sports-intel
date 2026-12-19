# Run Sports Intelligence on your iPhone, without your PC

After this one-time setup:
- GitHub refreshes the data and predictions about **every hour**, for free.
- It publishes the site as a private-feeling web app protected by your 6-digit code.
- You open it from an icon on your iPhone home screen.

Your PC can be off. The PC version keeps working as before, if you still want it.

**What runs where**
- **GitHub Actions** (free for public projects) runs the same steps as your PC: it downloads ESPN data, updates the database, retrains, predicts, and checks past predictions.
- **GitHub Pages** (free) hosts the site.
- The data is **encrypted with your access code**, so the files on the internet are unreadable without it.
- The combination builder, search, screener, odds calculator and assistant run **inside your phone's browser**.

---

## One-time setup (about 15 minutes of your time, then about an hour of waiting)

### 1. Install Git and the GitHub command-line tool on your PC
Open PowerShell and run these two commands:

```powershell
winget install --id Git.Git -e
```
```powershell
winget install --id GitHub.cli -e
```

Close and reopen PowerShell afterwards.

### 2. Sign in to GitHub from the PC
```powershell
gh auth login
```

Choose **GitHub.com**, then **HTTPS**, then **Yes** (authenticate Git), then **Login with a web browser**. Copy the one-time code it shows, press Enter, and approve in the browser. Only you type your GitHub password, on github.com.

### 3. Upload the project to a new public repository
Tell Claude "push it", or run these yourself from the project folder:

```powershell
cd "$HOME\Documents\Sports Intelligence Platform"
```
```powershell
git init -b main; git add .; git commit -m "Sports Intelligence"
```
```powershell
gh repo create sports-intel --public --source . --push
```

**Not uploaded** (excluded by `.gitignore`):
- your `.env` files (keys and the access code);
- the database;
- the models;
- local logs.

### 4. Add your access code as a secret
1. On github.com, open your new **sports-intel** repository.
2. Go to **Settings → Secrets and variables → Actions → New repository secret**.
3. Fill in:
   - Name: `ACCESS_CODE`
   - Secret: your 6-digit code
4. Click **Add secret**.

Secrets are never shown publicly, not even in logs.

### 5. Turn on GitHub Pages
Go to **Settings → Pages → Build and deployment → Source:** choose **GitHub Actions**.

### 6. Run the first update
1. Open the **Actions** tab. If GitHub asks, click **"I understand my workflows, go ahead and enable them"**.
2. Click **Update data and publish site → Run workflow → Run workflow**.
3. The **first run takes a long time** (roughly 1–3 hours), because it builds the whole database from scratch: NBA since October 2025, and all football competitions. Later runs take a few minutes each.
4. When it shows a green tick, the site address is shown in the run summary. It is usually `https://<your-username>.github.io/sports-intel/`.

### 7. Put it on your iPhone home screen
1. Open the site address in **Safari** on your iPhone.
2. Enter your 6-digit code (the phone remembers it).
3. Tap **Share** (the square with the arrow up), then **Add to Home Screen**, then **Add**.

The icon opens full-screen, like an app. Send your friends the same address and code.

### 8. (Optional) Stop the PC version starting with Windows
```powershell
cd "$HOME\Documents\Sports Intelligence Platform"; .\remove-autostart.ps1
```

---

## Good to know

- **Updates:** about every hour. GitHub can delay scheduled runs by 5–30 minutes when it is busy. Settings in the app shows the time of the last update. A run can also be started by hand from the **Actions** tab (step 6).
- **Changing the code:**
  1. Edit the `ACCESS_CODE` secret.
  2. Run the workflow once.
  3. Every phone will ask for the new code.
- **How strong the lock is:** the code keeps casual visitors and search engines out, and the data files are encrypted. But a 6-digit code can be guessed by someone determined, with a computer and time. Treat it as privacy, not bank-level security. Nothing in it is personal, and no keys are stored on the site.
- **What is public:** the project's **source code** is visible on GitHub (that is what makes Actions free). The **data and predictions** are only in the encrypted files.
- **Differences from the PC version:**
  - No accounts: saved analyses are stored on each phone.
  - The AI write-up in the combination builder is off (it needs a paid Claude API key). The statistical evaluation, alternatives and verdict still work.
  - The prediction history starts fresh in the cloud, from the first run. Backtests are rebuilt automatically.
  - Live scores update only once an hour.
- **If a run fails:** open the run in the **Actions** tab to see which step failed. The site keeps showing the last good update until the next successful run.
- **Keeping it running:** GitHub pauses scheduled jobs in projects with no activity for 60 days. The workflow makes a tiny automatic commit every ~45 days to prevent that.
