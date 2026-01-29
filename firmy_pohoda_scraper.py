#!/usr/bin/env python3
"""
Firmy.POHODA.cz Scraper
Scrapes business listings from firmy.pohoda.cz categories.
Extracts: name, IČ, address, phone, email, website, description, Stormware products.
"""

import requests
from bs4 import BeautifulSoup
import pandas as pd
import time
import re
import os
from tqdm import tqdm
from urllib.parse import urljoin, urlparse, parse_qs
import random
import json

# Configuration - URLs to scrape
CATEGORY_URLS = [
    "https://firmy.pohoda.cz/?krajid=30&categoryid=13",
    "https://firmy.pohoda.cz/?categoryid=51&krajid=30",
    "https://firmy.pohoda.cz/?krajid=18&categoryid=65",
    "https://firmy.pohoda.cz/?krajid=38&categoryid=65",
    "https://firmy.pohoda.cz/?krajid=34&categoryid=65",
    "https://firmy.pohoda.cz/?krajid=11&categoryid=65",
    "https://firmy.pohoda.cz/?krajid=36&categoryid=65",
    "https://firmy.pohoda.cz/?krajid=10&categoryid=65",
    "https://firmy.pohoda.cz/?krajid=24&categoryid=65",
    "https://firmy.pohoda.cz/?krajid=21&categoryid=65",
    "https://firmy.pohoda.cz/?krajid=32&categoryid=65",
    "https://firmy.pohoda.cz/?krajid=40&categoryid=65",
    "https://firmy.pohoda.cz/?krajid=16&categoryid=65",
    "https://firmy.pohoda.cz/?krajid=41&categoryid=65",
    "https://firmy.pohoda.cz/?krajid=30&categoryid=65",
    "https://firmy.pohoda.cz/?krajid=27&categoryid=65",
]

# Output files
OUTPUT_CSV = "firmy_pohoda_scraped.csv"
OUTPUT_XLSX = "firmy_pohoda_scraped.xlsx"
CHECKPOINT_FILE = "firmy_pohoda_checkpoint.json"

# Request settings
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
    "Accept-Language": "cs-CZ,cs;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
}

# Rate limiting (seconds between requests)
MIN_DELAY = 1.0
MAX_DELAY = 2.5

# Base URL
BASE_URL = "https://firmy.pohoda.cz"


def get_session():
    """Create a requests session with retry logic."""
    session = requests.Session()
    session.headers.update(HEADERS)
    return session


def random_delay():
    """Add random delay between requests to be polite."""
    time.sleep(random.uniform(MIN_DELAY, MAX_DELAY))


def fetch_page(session, url, retries=3):
    """Fetch a page with retry logic."""
    for attempt in range(retries):
        try:
            response = session.get(url, timeout=30)
            response.raise_for_status()
            return response.text
        except requests.RequestException as e:
            print(f"  Error fetching {url}: {e}")
            if attempt < retries - 1:
                print(f"  Retrying in 5 seconds... (attempt {attempt + 2}/{retries})")
                time.sleep(5)
            else:
                print(f"  Failed after {retries} attempts")
                return None
    return None


def get_total_pages(soup):
    """Extract total number of pages from pagination."""
    # Look for pagination text like "Zobrazeny výsledky 1-50 (z 153)"
    page_text = soup.get_text()
    
    # Pattern: "Zobrazeny výsledky X-Y (z TOTAL)"
    match = re.search(r'Zobrazeny výsledky \d+-(\d+) \(z (\d+)\)', page_text)
    if match:
        per_page = int(match.group(1))
        total = int(match.group(2))
        total_pages = (total + per_page - 1) // per_page  # Ceiling division
        return total_pages
    
    # Alternative: look for pagination links
    pagination_links = soup.find_all('a', href=re.compile(r'page=\d+'))
    max_page = 1
    for link in pagination_links:
        href = link.get('href', '')
        page_match = re.search(r'page=(\d+)', href)
        if page_match:
            page_num = int(page_match.group(1))
            if page_num > max_page:
                max_page = page_num
    
    return max_page


def extract_company_links(soup):
    """Extract company detail page links from listing page."""
    company_links = []
    
    # Skip patterns - these are navigation pages, not company detail pages
    skip_patterns = [
        '/about/',
        '/firmy-pohoda/$',
        '/firmy-pohoda/danovi-poradci/$',
        '/firmy-pohoda/ucetni-v-pohode/$',
    ]
    
    # Find all links that go to company detail pages
    # Pattern: /firmy-pohoda/company-name/ or /firmy-pohoda/danovi-poradci/company-name/
    for link in soup.find_all('a', href=True):
        href = link.get('href', '')
        # Match company detail URLs
        if re.match(r'^/firmy-pohoda/[\w-]+', href) and not href.endswith('/firmy-pohoda/'):
            # Skip navigation and special pages
            skip = False
            for pattern in skip_patterns:
                if pattern in href or re.search(pattern, href):
                    skip = True
                    break
            
            if skip:
                continue
            
            full_url = urljoin(BASE_URL, href)
            # Skip pagination and navigation links
            if 'page=' not in href and 'categoryid=' not in href and 'krajid=' not in href:
                # Get company name from link text
                name = link.get_text(strip=True)
                # Validate name - should be a company name, not navigation text
                if name and len(name) > 1:
                    # Skip common navigation texts
                    if name.lower() in ['výhody registrace', 'přidat firmu', 'upravit zápis', 
                                        'o projektu', 'kontakt', 'právní ujednání']:
                        continue
                    company_links.append({
                        'name': name,
                        'detail_url': full_url
                    })
    
    # Remove duplicates based on URL
    seen_urls = set()
    unique_companies = []
    for company in company_links:
        if company['detail_url'] not in seen_urls:
            seen_urls.add(company['detail_url'])
            unique_companies.append(company)
    
    return unique_companies


def extract_company_details(soup, detail_url):
    """Extract all company details from detail page."""
    details = {
        'detail_url': detail_url,
        'name': '',
        'description': '',
        'ico': '',
        'address': '',
        'phone': '',
        'email': '',
        'www': '',
        'categories': '',
        'stormware_products': ''
    }
    
    # Get all tables first
    tables = soup.find_all('table')
    
    # Extract company name from h1 (inside first table cell)
    heading = soup.find('h1')
    if heading:
        details['name'] = heading.get_text(strip=True)
    
    # Extract description and website from the first table
    # Structure: Table 0, Cell 1 contains: h1 (name), p (website), p (description), p (empty)
    if tables:
        first_table = tables[0]
        cells = first_table.find_all('td')
        if len(cells) >= 2:
            # Second cell contains the content
            content_cell = cells[1]
            paragraphs = content_cell.find_all('p')
            for p in paragraphs:
                text = p.get_text(strip=True)
                if not text:
                    continue
                # Skip URLs - those are website links
                if text.startswith('http') or text.startswith('www'):
                    # This might be the website if www is empty
                    if not details['www']:
                        link = p.find('a')
                        if link:
                            details['www'] = link.get('href', '') or text
                    continue
                # This is likely the description
                if len(text) > 5:
                    details['description'] = text
                    break
    
    # Find contact details table
    for table in tables:
        rows = table.find_all('tr')
        for row in rows:
            cells = row.find_all(['td', 'th'])
            if len(cells) >= 2:
                label = cells[0].get_text(strip=True).lower()
                value = cells[1].get_text(strip=True)
                
                if 'ič' in label and ':' in cells[0].get_text():
                    details['ico'] = value
                elif 'adresa' in label:
                    # Get full address including line breaks
                    address_parts = []
                    for content in cells[1].strings:
                        part = content.strip()
                        if part:
                            address_parts.append(part)
                    details['address'] = ', '.join(address_parts) if address_parts else value
                elif 'telefon' in label:
                    details['phone'] = value
                elif 'e-mail' in label or 'email' in label:
                    # Try to get email from link
                    email_link = cells[1].find('a')
                    if email_link:
                        href = email_link.get('href', '')
                        if href.startswith('mailto:'):
                            details['email'] = href.replace('mailto:', '')
                        else:
                            details['email'] = email_link.get_text(strip=True)
                    else:
                        details['email'] = value
                elif 'www' in label:
                    # Get website URL
                    www_link = cells[1].find('a')
                    if www_link:
                        details['www'] = www_link.get('href', '') or www_link.get_text(strip=True)
                    else:
                        details['www'] = value
    
    # Also try to extract website from the top section (sometimes displayed differently)
    if not details['www']:
        for link in soup.find_all('a', href=True):
            href = link.get('href', '')
            text = link.get_text(strip=True)
            if href.startswith('http') and 'pohoda.cz' not in href and 'stormware' not in href.lower():
                if text and 'http' in text:
                    details['www'] = href
                    break
    
    # Clean up www - remove invalid entries like just "http://"
    if details['www'] and details['www'] in ['http://', 'https://', 'http', 'https']:
        details['www'] = ''
    
    # Extract categories - look for table with "kategori" in text
    categories = []
    for table in tables:
        table_text = table.get_text()
        if 'kategori' in table_text.lower():
            for link in table.find_all('a', href=True):
                href = link.get('href', '')
                if 'categoryid' in href or 'krajid' in href:
                    cat_text = link.get_text(strip=True)
                    if cat_text and cat_text not in categories:
                        categories.append(cat_text)
    
    details['categories'] = '; '.join(categories)
    
    # Extract Stormware products
    products = []
    
    # Look for "Používané produkty STORMWARE" section - it's usually the last table
    # The products are shown as images with alt tags like "POHODA", "PAMICA", "TAX", "GLX"
    for table in tables:
        table_text = table.get_text()
        if 'STORMWARE' in table_text or 'produkty' in table_text.lower():
            # Found the products table - extract from images
            for img in table.find_all('img', alt=True):
                alt = img.get('alt', '').strip().upper()
                # Common Stormware products: POHODA, PAMICA, TAX, GLX
                if alt in ['POHODA', 'PAMICA', 'TAX', 'GLX']:
                    if alt not in products:
                        products.append(alt)
                # Also check src path for product names
                src = img.get('src', '').lower()
                for product in ['pohoda', 'pamica', 'tax', 'glx']:
                    if product in src:
                        product_name = product.upper()
                        if product_name not in products:
                            products.append(product_name)
    
    # Fallback: search entire page for product images if not found in table
    if not products:
        for img in soup.find_all('img'):
            src = img.get('src', '').lower()
            alt = img.get('alt', '').strip().upper()
            # Check if this is a Stormware product image
            if 'produkty' in src or 'ico' in src:
                for product in ['pohoda', 'pamica', 'tax', 'glx']:
                    if product in src or product.upper() == alt:
                        product_name = product.upper()
                        if product_name not in products:
                            products.append(product_name)
    
    details['stormware_products'] = '; '.join(products)
    
    return details


def scrape_listing_page(session, url):
    """Scrape a single listing page and return company info."""
    html = fetch_page(session, url)
    if not html:
        return [], 1
    
    soup = BeautifulSoup(html, 'html.parser')
    companies = extract_company_links(soup)
    total_pages = get_total_pages(soup)
    
    return companies, total_pages


def scrape_detail_page(session, url):
    """Scrape company detail page."""
    html = fetch_page(session, url)
    if not html:
        return {}
    
    soup = BeautifulSoup(html, 'html.parser')
    return extract_company_details(soup, url)


def get_category_info(url):
    """Extract category info from URL for logging."""
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    kraj_id = params.get('krajid', ['?'])[0]
    cat_id = params.get('categoryid', ['?'])[0]
    return f"kraj={kraj_id}, category={cat_id}"


def scrape_category(session, category_url, existing_urls=None):
    """Scrape all pages of a category."""
    if existing_urls is None:
        existing_urls = set()
    
    category_info = get_category_info(category_url)
    print(f"\n{'='*60}")
    print(f"Scraping category: {category_info}")
    print(f"URL: {category_url}")
    print('='*60)
    
    all_companies = []
    
    # Get first page to determine pagination
    print("Fetching first page to check pagination...")
    companies, total_pages = scrape_listing_page(session, category_url)
    
    # Filter out duplicates
    new_companies = []
    for c in companies:
        if c.get('detail_url') and c['detail_url'] not in existing_urls:
            new_companies.append(c)
            existing_urls.add(c['detail_url'])
    
    all_companies.extend(new_companies)
    print(f"Found {len(companies)} companies on page 1 ({len(new_companies)} new)")
    print(f"Total pages: {total_pages}")
    
    # Scrape remaining pages
    for page_num in range(2, total_pages + 1):
        random_delay()
        
        # Construct page URL
        if '?' in category_url:
            page_url = f"{category_url}&page={page_num}"
        else:
            page_url = f"{category_url}?page={page_num}"
        
        print(f"Fetching page {page_num}/{total_pages}...")
        
        companies, _ = scrape_listing_page(session, page_url)
        
        # Filter out duplicates
        new_count = 0
        for c in companies:
            if c.get('detail_url') and c['detail_url'] not in existing_urls:
                all_companies.append(c)
                existing_urls.add(c['detail_url'])
                new_count += 1
        
        print(f"  Found {len(companies)} companies, {new_count} new")
        
        # Stop if no companies found (end of pagination)
        if len(companies) == 0:
            print("  No more companies found, stopping pagination")
            break
    
    print(f"\nTotal unique companies from this category: {len(all_companies)}")
    return all_companies


def enrich_with_details(session, companies):
    """Enrich company data by visiting detail pages."""
    print(f"\n{'='*60}")
    print(f"Fetching details for {len(companies)} companies...")
    print('='*60)
    
    enriched = []
    
    for i, company in enumerate(tqdm(companies, desc="Fetching details")):
        detail_url = company.get('detail_url')
        
        if detail_url:
            random_delay()
            details = scrape_detail_page(session, detail_url)
            
            # Merge details with company data
            if details:
                # Use detail page name if available, otherwise keep listing name
                if not details.get('name'):
                    details['name'] = company.get('name', '')
                enriched.append(details)
            else:
                enriched.append(company)
        else:
            enriched.append(company)
        
        # Save checkpoint every 50 companies
        if (i + 1) % 50 == 0:
            save_checkpoint(enriched, i + 1)
    
    return enriched


def save_checkpoint(companies, count):
    """Save checkpoint to allow resuming."""
    checkpoint = {
        'count': count,
        'companies': companies
    }
    with open(CHECKPOINT_FILE, 'w', encoding='utf-8') as f:
        json.dump(checkpoint, f, ensure_ascii=False, indent=2)
    print(f"\n  Checkpoint saved at {count} companies")


def load_checkpoint():
    """Load checkpoint if exists."""
    if os.path.exists(CHECKPOINT_FILE):
        with open(CHECKPOINT_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return None


def save_results(companies, csv_filename, xlsx_filename):
    """Save companies to CSV and Excel files."""
    # Define column order
    columns = [
        'name',
        'ico',
        'address',
        'phone',
        'email',
        'www',
        'description',
        'categories',
        'stormware_products',
        'source_category',
        'detail_url',
    ]
    
    # Ensure all columns exist
    for c in companies:
        for col in columns:
            if col not in c:
                c[col] = ''
    
    df = pd.DataFrame(companies)
    
    # Reorder columns (only include existing ones)
    existing_cols = [c for c in columns if c in df.columns]
    other_cols = [c for c in df.columns if c not in columns]
    df = df[existing_cols + other_cols]
    
    # Save to CSV
    df.to_csv(csv_filename, index=False, encoding='utf-8-sig')
    print(f"\nSaved {len(companies)} companies to {csv_filename}")
    
    # Save to Excel
    df.to_excel(xlsx_filename, index=False, engine='openpyxl')
    print(f"Saved {len(companies)} companies to {xlsx_filename}")


def main():
    """Main scraping function."""
    print("="*60)
    print("Firmy.POHODA.cz Scraper")
    print("="*60)
    
    session = get_session()
    all_companies = []
    seen_urls = set()
    
    # Check for checkpoint
    checkpoint = load_checkpoint()
    if checkpoint:
        print(f"\nFound checkpoint with {checkpoint['count']} companies")
        user_input = input("Resume from checkpoint? (y/n): ").strip().lower()
        if user_input == 'y':
            all_companies = checkpoint['companies']
            seen_urls = {c.get('detail_url') for c in all_companies if c.get('detail_url')}
            print(f"Loaded {len(all_companies)} companies from checkpoint")
    
    # Scrape all categories
    for category_url in CATEGORY_URLS:
        category_companies = scrape_category(session, category_url, seen_urls)
        
        # Add source category
        category_info = get_category_info(category_url)
        for c in category_companies:
            c['source_category'] = category_info
        
        all_companies.extend(category_companies)
        
        # Save intermediate results
        if all_companies:
            save_results(all_companies, OUTPUT_CSV.replace('.csv', '_partial.csv'), 
                        OUTPUT_XLSX.replace('.xlsx', '_partial.xlsx'))
        print(f"\nTotal companies collected so far: {len(all_companies)}")
    
    print(f"\n{'='*60}")
    print(f"Finished scraping listings. Total: {len(all_companies)} companies")
    print('='*60)
    
    # Enrich with detail page data
    all_companies = enrich_with_details(session, all_companies)
    
    # Save final results
    save_results(all_companies, OUTPUT_CSV, OUTPUT_XLSX)
    
    # Clean up checkpoint
    if os.path.exists(CHECKPOINT_FILE):
        os.remove(CHECKPOINT_FILE)
    
    # Clean up partial files
    partial_csv = OUTPUT_CSV.replace('.csv', '_partial.csv')
    partial_xlsx = OUTPUT_XLSX.replace('.xlsx', '_partial.xlsx')
    if os.path.exists(partial_csv):
        os.remove(partial_csv)
    if os.path.exists(partial_xlsx):
        os.remove(partial_xlsx)
    
    print("\n" + "="*60)
    print("Scraping complete!")
    print(f"Output saved to: {OUTPUT_CSV} and {OUTPUT_XLSX}")
    print("="*60)
    
    # Show sample
    if all_companies:
        print("\nSample data (first company):")
        for key, value in list(all_companies[0].items())[:10]:
            print(f"  {key}: {value}")


if __name__ == '__main__':
    main()
