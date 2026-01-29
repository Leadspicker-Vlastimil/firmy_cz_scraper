# Firmy.cz Scraper

This folder contains scrapers for extracting accounting business data from firmy.cz.

## ⚠️ Important Note

Firmy.cz uses Seznam's Consent Management Platform (CMP) which actively blocks automated access. The scrapers include consent handling, but you may need to **run in non-headless mode** and manually click the consent button the first time.

## Files

1. **`firmy_cz_scraper_selenium.py`** - Selenium-based scraper (recommended)
2. **`firmy_cz_scraper_playwright.py`** - Playwright-based scraper (alternative)
3. **`firmy_cz_scraper.py`** - Simple requests-based scraper (may not work due to consent)

## Installation

```bash
# Install dependencies
pip3 install selenium webdriver-manager pandas tqdm beautifulsoup4 lxml

# For Playwright version
pip3 install playwright
python3 -m playwright install chromium
```

## Usage

### Recommended: Selenium Scraper

```bash
python3 firmy_cz_scraper_selenium.py
```

**The browser window will open visibly.** If you see a consent popup:
1. The script will try to click it automatically
2. If it fails, **manually click "Souhlasím"** in the browser
3. The script will continue once consent is given

### Alternative: Playwright Scraper

```bash
python3 firmy_cz_scraper_playwright.py
```

## Categories Scraped

- Účetní služby (main category)
- Auditorské společnosti
- Daňové poradenství
- Komora certifikovaných účetních
- Mzdové účetnictví
- Offshore poradenství
- Účetní poradenství
- Vedení účetnictví

## Output

The scraper creates `firmy_cz_scraped.csv` with the following columns:

| Column | Description |
|--------|-------------|
| name | Business name |
| email | Email address (from detail page) |
| telephone | Phone number |
| mobile | Mobile phone (from detail page) |
| website | Company website |
| ico | IČO (company ID) |
| datova_schranka | Data box ID |
| street_address | Street address |
| address_locality | City/town |
| postal_code | ZIP code |
| full_address | Complete address |
| description | Business description |
| categories | Business categories |
| rating_value | Average rating |
| rating_count | Number of reviews |
| latitude | GPS latitude |
| longitude | GPS longitude |
| detail_url | URL to firmy.cz detail page |
| source_category | Which category the business was scraped from |

## Features

- **Pagination handling** - Scrapes all pages in each category
- **Deduplication** - Same business won't be scraped twice even if in multiple categories
- **Checkpointing** - Progress is saved every 50 businesses; can resume if interrupted
- **Detail page enrichment** - Visits each business's detail page to get email, IČO, etc.
- **Rate limiting** - Random delays between requests to be respectful

## Troubleshooting

### "Target window already closed" error
- The browser is crashing due to bot detection
- Try running with `HEADLESS = False` in the script
- Manually interact with the consent popup

### Consent loop
- The script keeps getting redirected to consent page
- Open firmy.cz manually in Chrome, accept cookies, then run the script
- The cookies will be shared

### No businesses found
- The page structure might have changed
- Check if the website is accessible manually
- The consent system might be blocking

## Manual Workaround

If automation doesn't work, you can:

1. Open Chrome Developer Tools (F12)
2. Go to Network tab
3. Browse firmy.cz categories manually
4. Export the JSON-LD data from each page

The JSON-LD data in each `<article class="premiseBox">` contains structured business info.

## Legal Note

Scraping should be done responsibly and in accordance with the website's terms of service. Use this for legitimate business purposes only.
