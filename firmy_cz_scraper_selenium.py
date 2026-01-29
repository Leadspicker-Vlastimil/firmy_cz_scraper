#!/usr/bin/env python3
"""
Firmy.cz Scraper using Selenium
Scrapes business listings from firmy.cz accounting categories.

Usage:
    pip3 install selenium webdriver-manager pandas tqdm beautifulsoup4 lxml
    python3 firmy_cz_scraper_selenium.py
"""

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from webdriver_manager.chrome import ChromeDriverManager
from bs4 import BeautifulSoup
import json
import pandas as pd
import re
import os
import time
from tqdm import tqdm
import random

# Configuration
CATEGORIES = [
    "https://www.firmy.cz/Banky-a-financni-sluzby/Ucetni-sluzby",
    "https://www.firmy.cz/Banky-a-financni-sluzby/Ucetni-sluzby/Auditorske-spolecnosti",
    "https://www.firmy.cz/Banky-a-financni-sluzby/Ucetni-sluzby/Danove-poradenstvi",
    "https://www.firmy.cz/Banky-a-financni-sluzby/Ucetni-sluzby/Komora-certifikovanych-ucetnich",
    "https://www.firmy.cz/Banky-a-financni-sluzby/Ucetni-sluzby/Mzdove-ucetnictvi",
    "https://www.firmy.cz/Banky-a-financni-sluzby/Ucetni-sluzby/Offshore-poradenstvi",
    "https://www.firmy.cz/Banky-a-financni-sluzby/Ucetni-sluzby/Ucetni-poradenstvi",
    "https://www.firmy.cz/Banky-a-financni-sluzby/Ucetni-sluzby/Vedeni-ucetnictvi",
]

# Output file
OUTPUT_CSV = "firmy_cz_scraped.csv"
CHECKPOINT_FILE = "firmy_cz_checkpoint.json"

# Rate limiting
MIN_DELAY = 1.5
MAX_DELAY = 3.0

# Run in headless mode? Set to False to see the browser (helps debug consent issues)
HEADLESS = False


def random_delay():
    """Random delay between requests."""
    time.sleep(random.uniform(MIN_DELAY, MAX_DELAY))


def create_driver():
    """Create Chrome WebDriver with proper settings."""
    chrome_options = Options()
    
    # Basic settings
    chrome_options.add_argument('--disable-gpu')
    chrome_options.add_argument('--no-sandbox')
    chrome_options.add_argument('--disable-dev-shm-usage')
    chrome_options.add_argument('--window-size=1920,1080')
    chrome_options.add_argument('--lang=cs-CZ')
    
    # Anti-detection settings
    chrome_options.add_argument('--disable-blink-features=AutomationControlled')
    chrome_options.add_experimental_option('excludeSwitches', ['enable-automation'])
    chrome_options.add_experimental_option('useAutomationExtension', False)
    
    if HEADLESS:
        chrome_options.add_argument('--headless=new')
    
    # Use webdriver-manager to get correct ChromeDriver version
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=chrome_options)
    
    # Execute CDP commands to remove webdriver property
    driver.execute_cdp_cmd('Page.addScriptToEvaluateOnNewDocument', {
        'source': '''
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined
            });
        '''
    })
    
    return driver


def handle_consent(driver, timeout=15):
    """Handle cookie consent popup if present."""
    try:
        # Check if on consent page
        if 'cmp.seznam.cz' in driver.current_url or 'nastaveni-souhlasu' in driver.current_url:
            print("  Handling consent page...")
            
            # Wait for page to load
            time.sleep(2)
            
            # Try different button selectors
            consent_xpaths = [
                "//button[contains(text(), 'Souhlasím')]",
                "//button[contains(text(), 'Přijmout vše')]",
                "//button[contains(text(), 'Povolit vše')]",
                "//button[contains(., 'Souhlasím')]",
            ]
            
            for xpath in consent_xpaths:
                try:
                    button = WebDriverWait(driver, timeout).until(
                        EC.element_to_be_clickable((By.XPATH, xpath))
                    )
                    print(f"  Found consent button, clicking...")
                    button.click()
                    time.sleep(3)
                    print(f"  Consent accepted. New URL: {driver.current_url}")
                    return True
                except TimeoutException:
                    continue
            
            # Fallback: try to find and click any button with consent-related text
            try:
                buttons = driver.find_elements(By.TAG_NAME, 'button')
                for button in buttons:
                    text = button.text.strip()
                    if text and ('souhlasím' in text.lower() or 'přijmout' in text.lower()):
                        print(f"  Found button with text: '{text}'")
                        button.click()
                        time.sleep(3)
                        return True
            except:
                pass
            
            print("  Warning: Could not find consent button")
        
        return False
    except Exception as e:
        print(f"  Consent handling error: {e}")
        return False


def safe_navigate(driver, url, max_retries=3):
    """Navigate to URL with consent handling."""
    for attempt in range(max_retries):
        try:
            print(f"  Navigating to: {url[:80]}...")
            driver.get(url)
            time.sleep(2)
            
            # Handle consent if needed
            if 'cmp.seznam.cz' in driver.current_url:
                handle_consent(driver)
                time.sleep(2)
            
            # Check if we're on target page
            if 'firmy.cz' in driver.current_url and 'cmp' not in driver.current_url:
                # Wait for content to load
                try:
                    WebDriverWait(driver, 10).until(
                        EC.presence_of_element_located((By.CLASS_NAME, 'premiseBox'))
                    )
                except:
                    pass
                return True
            
            print(f"  Attempt {attempt + 1} failed, current URL: {driver.current_url}")
                
        except Exception as e:
            print(f"  Navigation error (attempt {attempt + 1}): {e}")
        
        time.sleep(2)
    
    # Final check
    return 'firmy.cz' in driver.current_url and 'cmp' not in driver.current_url


def extract_businesses_from_page(driver):
    """Extract business data from current page."""
    businesses = []
    
    try:
        soup = BeautifulSoup(driver.page_source, 'lxml')
        articles = soup.find_all('article', class_='premiseBox')
        
        for article in articles:
            business = {}
            
            # Extract JSON-LD data
            script = article.find('script', type='application/ld+json')
            if script:
                try:
                    data = json.loads(script.string)
                    if data.get('@type') == 'LocalBusiness':
                        business['name'] = data.get('name', '')
                        business['description'] = data.get('description', '')
                        business['telephone'] = data.get('telephone', '')
                        business['firmy_url'] = data.get('url', '')
                        business['image'] = data.get('image', '')
                        
                        # Address
                        address = data.get('address', {})
                        if address:
                            business['street_address'] = address.get('streetAddress', '')
                            business['address_locality'] = address.get('addressLocality', '')
                            business['postal_code'] = address.get('postalCode', '')
                            business['address_country'] = address.get('addressCountry', '')
                        
                        # Build full address
                        addr_parts = [
                            business.get('street_address', ''),
                            business.get('postal_code', ''),
                            business.get('address_locality', '')
                        ]
                        business['full_address'] = ', '.join(p for p in addr_parts if p)
                        
                        # Geo
                        geo = data.get('geo', {})
                        if geo:
                            business['latitude'] = geo.get('latitude', '')
                            business['longitude'] = geo.get('longitude', '')
                        
                        # Rating
                        rating = data.get('aggregateRating', {})
                        if rating:
                            business['rating_value'] = rating.get('ratingValue', '')
                            business['rating_count'] = rating.get('ratingCount', '')
                        
                        # Website from sameAs
                        same_as = data.get('sameAs', [])
                        if same_as:
                            if isinstance(same_as, list):
                                for url in same_as:
                                    if 'firmy.cz' not in url:
                                        business['website'] = url
                                        break
                            elif isinstance(same_as, str) and 'firmy.cz' not in same_as:
                                business['website'] = same_as
                                
                except json.JSONDecodeError:
                    pass
            
            # Extract detail URL
            link = article.find('a', class_='titleLinkOverlay')
            if link and link.get('href'):
                href = link['href']
                if href.startswith('/'):
                    business['detail_url'] = 'https://www.firmy.cz' + href
                else:
                    business['detail_url'] = href
            
            # Extract premise ID
            premise_data = article.get('data-dot-data')
            if premise_data:
                try:
                    pdata = json.loads(premise_data)
                    business['premise_id'] = pdata.get('premise-id', '')
                except:
                    pass
            
            if business.get('name') or business.get('detail_url'):
                businesses.append(business)
                
    except Exception as e:
        print(f"  Error extracting businesses: {e}")
    
    return businesses


def get_total_pages(driver):
    """Get total number of pages from pagination."""
    max_page = 1
    items_per_page = 15  # firmy.cz shows ~15 items per page
    
    try:
        soup = BeautifulSoup(driver.page_source, 'lxml')
        page_text = soup.get_text()
        
        # Method 1: Look for "z celkem X nalezených" text (most reliable)
        # Example: "Zobrazujeme výsledky 1–14 z celkem 3298 nalezených"
        total_patterns = [
            r'z celkem\s+(\d[\d\s]*)\s*nalezen',
            r'z celkem\s+(\d[\d\s]*)',
            r'celkem\s+(\d[\d\s]*)\s*firem',
            r'(\d[\d\s]*)\s*nalezených',
        ]
        
        for pattern in total_patterns:
            match = re.search(pattern, page_text, re.IGNORECASE)
            if match:
                total_str = match.group(1).replace(' ', '').replace('\xa0', '')
                try:
                    total = int(total_str)
                    estimated = (total + items_per_page - 1) // items_per_page
                    if estimated > max_page:
                        max_page = estimated
                        print(f"  Total results: {total}, estimated pages: {estimated}")
                    break
                except ValueError:
                    continue
        
        # Method 2: Look for pagination links
        page_links = soup.find_all('a', href=re.compile(r'[?&]page=\d+'))
        for link in page_links:
            href = link.get('href', '')
            match = re.search(r'[?&]page=(\d+)', href)
            if match:
                page_num = int(match.group(1))
                if page_num > max_page:
                    max_page = page_num
        
        # Method 3: Look for last page number in pagination text
        pagination_div = soup.find('div', class_=re.compile(r'pagination'))
        if pagination_div:
            nums = re.findall(r'\b(\d+)\b', pagination_div.get_text())
            for n in nums:
                try:
                    num = int(n)
                    if num > max_page and num < 1000:
                        max_page = num
                except ValueError:
                    continue
                
    except Exception as e:
        print(f"  Error getting pagination: {e}")
    
    return max_page


def extract_detail_info(driver):
    """Extract detailed information from a detail page."""
    details = {}
    
    try:
        soup = BeautifulSoup(driver.page_source, 'lxml')
        page_text = soup.get_text()
        
        # Email
        email_link = soup.find('a', {'data-dot': 'e-mail'})
        if not email_link:
            email_link = soup.find('a', href=re.compile(r'^mailto:'))
        if email_link:
            href = email_link.get('href', '')
            if href.startswith('mailto:'):
                details['email'] = href.replace('mailto:', '').strip()
            else:
                details['email'] = email_link.get_text(strip=True)
        
        # IČO
        ico_patterns = [
            r'IČO[:\s]*(\d{8})',
            r'IČ[:\s]*(\d{8})',
            r'IČO[:\s]*(\d{7})',
        ]
        for pattern in ico_patterns:
            match = re.search(pattern, page_text, re.IGNORECASE)
            if match:
                details['ico'] = match.group(1)
                break
        
        # Datová schránka
        ds_match = re.search(r'[Dd]atová schránka[:\s]*([a-z0-9]{7})', page_text)
        if ds_match:
            details['datova_schranka'] = ds_match.group(1)
        
        # Website
        web_link = soup.find('a', {'data-dot': 'web'})
        if web_link:
            details['website'] = web_link.get('href', '') or web_link.get_text(strip=True)
        
        # Mobile
        mobile_match = re.search(r'Mobil[:\s]*([\+\d\s]+)', page_text)
        if mobile_match:
            details['mobile'] = mobile_match.group(1).strip()
        
        # Full address
        addr_div = soup.find('div', class_='valueAddress')
        if addr_div:
            details['full_address_detail'] = addr_div.get_text(strip=True)
        
        # Categories
        cat_section = soup.find('div', class_='detailTopCategories')
        if cat_section:
            cats = [a.get_text(strip=True) for a in cat_section.find_all('a')]
            if cats:
                details['categories'] = '; '.join(cats)
        
        # Full description
        desc_div = soup.find('div', class_='detailDescription')
        if desc_div:
            details['full_description'] = desc_div.get_text(strip=True)
            
    except Exception as e:
        print(f"  Error extracting details: {e}")
    
    return details


def scrape_category(driver, category_url, existing_urls):
    """Scrape all pages of a category."""
    print(f"\n{'='*60}")
    print(f"Scraping category: {category_url}")
    print('='*60)
    
    all_businesses = []
    
    # Navigate to first page
    print("Fetching first page...")
    if not safe_navigate(driver, category_url):
        print("Failed to load category page")
        return all_businesses
    
    # Extract businesses
    businesses = extract_businesses_from_page(driver)
    total_pages = get_total_pages(driver)
    
    # Add unique businesses
    new_count = 0
    for b in businesses:
        url = b.get('detail_url') or b.get('firmy_url')
        if url and url not in existing_urls:
            all_businesses.append(b)
            existing_urls.add(url)
            new_count += 1
    
    print(f"Found {len(businesses)} businesses on page 1 ({new_count} new)")
    print(f"Total pages estimated: {total_pages}")
    
    # Scrape remaining pages
    consecutive_empty = 0
    for page_num in range(2, total_pages + 1):  # Scrape all pages
        random_delay()
        
        # Construct page URL
        if '?' in category_url:
            page_url = f"{category_url}&page={page_num}"
        else:
            page_url = f"{category_url}?page={page_num}"
        
        print(f"Fetching page {page_num}/{total_pages}...")
        
        if not safe_navigate(driver, page_url):
            consecutive_empty += 1
            if consecutive_empty >= 3:
                print("  3 consecutive failures, stopping pagination")
                break
            continue
        
        businesses = extract_businesses_from_page(driver)
        
        # Add unique businesses
        new_count = 0
        for b in businesses:
            url = b.get('detail_url') or b.get('firmy_url')
            if url and url not in existing_urls:
                all_businesses.append(b)
                existing_urls.add(url)
                new_count += 1
        
        print(f"  Found {len(businesses)} businesses, {new_count} new")
        
        if len(businesses) > 0:
            consecutive_empty = 0
        else:
            consecutive_empty += 1
            if consecutive_empty >= 3:
                print("  No businesses found for 3 consecutive pages, stopping")
                break
    
    print(f"\nTotal unique businesses from this category: {len(all_businesses)}")
    return all_businesses


def enrich_with_details(driver, businesses):
    """Enrich business data by visiting detail pages."""
    print(f"\n{'='*60}")
    print(f"Enriching {len(businesses)} businesses with detail page data...")
    print('='*60)
    
    for i, business in enumerate(tqdm(businesses, desc="Fetching details")):
        detail_url = business.get('detail_url') or business.get('firmy_url')
        
        if detail_url:
            random_delay()
            
            if safe_navigate(driver, detail_url, max_retries=2):
                details = extract_detail_info(driver)
                
                # Merge details (don't overwrite existing values)
                for key, value in details.items():
                    if value and (key not in business or not business[key]):
                        business[key] = value
        
        # Save checkpoint every 50 businesses
        if (i + 1) % 50 == 0:
            save_checkpoint(businesses, i + 1)
    
    return businesses


def save_checkpoint(businesses, count):
    """Save checkpoint."""
    checkpoint = {'count': count, 'businesses': businesses}
    with open(CHECKPOINT_FILE, 'w', encoding='utf-8') as f:
        json.dump(checkpoint, f, ensure_ascii=False, indent=2)
    tqdm.write(f"  Checkpoint saved at {count} businesses")


def load_checkpoint():
    """Load checkpoint if exists."""
    if os.path.exists(CHECKPOINT_FILE):
        try:
            with open(CHECKPOINT_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except:
            return None
    return None


def save_to_csv(businesses, filename):
    """Save businesses to CSV."""
    columns = [
        'name', 'email', 'telephone', 'mobile', 'website', 'ico', 'datova_schranka',
        'street_address', 'address_locality', 'postal_code', 'full_address', 'full_address_detail',
        'description', 'full_description', 'categories', 'rating_value', 'rating_count',
        'latitude', 'longitude', 'detail_url', 'firmy_url', 'image', 'source_category', 'premise_id',
    ]
    
    for b in businesses:
        for col in columns:
            if col not in b:
                b[col] = ''
    
    df = pd.DataFrame(businesses)
    existing_cols = [c for c in columns if c in df.columns]
    other_cols = [c for c in df.columns if c not in columns]
    df = df[existing_cols + other_cols]
    df = df.loc[:, ~df.columns.duplicated()]
    
    df.to_csv(filename, index=False, encoding='utf-8-sig')
    print(f"\nSaved {len(businesses)} businesses to {filename}")


def main():
    """Main function."""
    print("="*60)
    print("Firmy.cz Scraper (Selenium)")
    print("="*60)
    print("\nNote: The browser window will open. Please don't close it.")
    print("If you see a consent popup, the script will try to click it automatically.")
    print("If it fails, you can manually click the consent button.\n")
    
    all_businesses = []
    seen_urls = set()
    
    # Check for checkpoint
    checkpoint = load_checkpoint()
    if checkpoint:
        print(f"Found checkpoint with {checkpoint['count']} businesses processed")
        response = input("Resume from checkpoint? (y/n): ").strip().lower()
        if response == 'y':
            all_businesses = checkpoint['businesses']
            seen_urls = {b.get('detail_url') or b.get('firmy_url') for b in all_businesses}
            seen_urls.discard(None)
            print(f"Loaded {len(all_businesses)} businesses from checkpoint")
    
    # Create driver
    print("\nStarting Chrome browser...")
    print("(webdriver-manager will download correct ChromeDriver version if needed)")
    driver = create_driver()
    
    try:
        # Scrape all categories
        for category_url in CATEGORIES:
            category_businesses = scrape_category(driver, category_url, seen_urls)
            
            # Add source category
            category_name = category_url.split('/')[-1]
            for b in category_businesses:
                b['source_category'] = category_name
            
            all_businesses.extend(category_businesses)
            
            # Save intermediate results
            save_to_csv(all_businesses, OUTPUT_CSV.replace('.csv', '_partial.csv'))
            print(f"\nTotal businesses collected so far: {len(all_businesses)}")
        
        print(f"\n{'='*60}")
        print(f"Finished scraping listings. Total: {len(all_businesses)} unique businesses")
        print('='*60)
        
        # Enrich with detail page data
        if all_businesses:
            all_businesses = enrich_with_details(driver, all_businesses)
        
    finally:
        print("\nClosing browser...")
        driver.quit()
    
    # Save final results
    save_to_csv(all_businesses, OUTPUT_CSV)
    
    # Cleanup
    if os.path.exists(CHECKPOINT_FILE):
        os.remove(CHECKPOINT_FILE)
    partial = OUTPUT_CSV.replace('.csv', '_partial.csv')
    if os.path.exists(partial):
        os.remove(partial)
    
    print("\n" + "="*60)
    print("Scraping complete!")
    print(f"Output saved to: {OUTPUT_CSV}")
    print("="*60)
    
    if all_businesses:
        print("\nSample data (first business):")
        sample = all_businesses[0]
        for key in ['name', 'email', 'telephone', 'ico', 'website', 'full_address']:
            print(f"  {key}: {sample.get(key, 'N/A')}")


if __name__ == '__main__':
    main()
