# Facebook Marketplace Monitor

A Python script that checks Facebook Marketplace for new listings matching your criteria and emails you a digest.

> **Note:** Facebook's Terms of Service prohibit automated scraping. Use this for personal, low-frequency monitoring only. Avoid running it too frequently or it may result in your account being flagged.

## Setup

### 1. Install dependencies

```bash
pip install -r requirements.txt
playwright install chromium
```

### 2. Configure

```bash
cp config.example.json config.json
```

Edit `config.json`:
- **`searches`** — add one block per item you're watching (see below)
- **`email`** — your SMTP settings (Gmail example included)
- **`output_file`** — where new listings are saved (default: `listings.json`)

#### Search options

| Field | Required | Example | Notes |
|---|---|---|---|
| `name` | No | `"Standing Desk"` | Label for email/logs |
| `query` | Yes | `"standing desk"` | Search keywords |
| `location` | Yes | `"seattle"` | City as it appears in Facebook's Marketplace URL (e.g. `nyc`, `los-angeles`) |
| `min_price` | No | `50` | Minimum price in dollars |
| `max_price` | No | `400` | Maximum price in dollars |
| `radius` | No | `40` | Search radius in miles |
| `condition` | No | `["new", "used_good"]` | Valid values: `new`, `used_like_new`, `used_good`, `used_fair` |

**Finding your city's location slug:** Go to `https://www.facebook.com/marketplace/` while logged in, and note the city slug in the URL (e.g. `facebook.com/marketplace/seattle/`).

#### Gmail app password

If using Gmail, you must use an [App Password](https://myaccount.google.com/apppasswords) rather than your account password. 2-factor authentication must be enabled first.

### 3. Log in (one-time)

```bash
python monitor.py --login
```

A browser window opens. Log in to Facebook, then press Enter back in the terminal. Your session is saved to `browser_profile/` and reused on future runs.

### 4. Run

```bash
python monitor.py
```

The script will:
1. Search each configured query headlessly
2. Track which listings it has already seen (in `seen_listings.json`)
3. Save new listings to `listings.json`
4. Email you a digest of new findings

### 5. Automate with cron

To run every 3 days at 9am:

```bash
crontab -e
```

Add:
```
0 9 */3 * *  cd /path/to/facebook-marketplace-monitor && python monitor.py >> monitor.log 2>&1
```

## Files

| File | Description |
|---|---|
| `monitor.py` | Main script |
| `config.json` | Your settings (not committed) |
| `browser_profile/` | Saved browser session (not committed) |
| `seen_listings.json` | Tracks listings already reported (not committed) |
| `listings.json` | All discovered listings (not committed) |

## Troubleshooting

- **"Not logged in"** — Run `python monitor.py --login` again; sessions can expire.
- **Email not sending** — For Gmail, ensure you're using an App Password, not your account password.
- **No results found** — Try your search manually on Facebook first to confirm the location slug and filters work.
- **Account issues** — Reduce run frequency; avoid running more than once per day.
