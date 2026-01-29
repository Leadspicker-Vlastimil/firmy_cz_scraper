#!/usr/bin/env python3
"""
Firmy.cz Scraper
Scrapes business listings from firmy.cz accounting categories.
Extracts: name, address, phone, email, IČO, website, description, etc.

Based on page structure analysis:
- Listing pages have JSON-LD in <script type="application/ld+json"> within <article class="premiseBox">
- Detail pages have contact info in <div class="detailBasicInfo">
"""

import requests
from bs4 import BeautifulSoup
import json
import pandas as pd
import time
import re
import os
from tqdm import tqdm
from urllib.parse import urljoin
import random
from http.cookiejar import CookieJar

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

# Request settings - mimic real browser
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
    "Accept-Language": "cs-CZ,cs;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Cache-Control": "max-age=0",
    "Sec-Ch-Ua": '"Not A(Brand";v="99", "Google Chrome";v="121", "Chromium";v="121"',
    "Sec-Ch-Ua-Mobile": "?0",
    "Sec-Ch-Ua-Platform": '"macOS"',
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}

# Rate limiting (seconds between requests)
MIN_DELAY = 1.5
MAX_DELAY = 3.0


def get_session():
    """Create a requests session with cookies and retry logic."""
    session = requests.Session()
    session.headers.update(HEADERS)
    
    # Set consent cookie to bypass consent page
    # This simulates accepting cookies
    session.cookies.set('euconsent-v2', 'CPyeC4APyeC4AAHABBENDBCgAP_AAH_AACiQJNNd_H__bW9r8X7_aft0eY1P9_j77uQzDhfNk-8F3L_W_LwX_2E7NF36tq4KmR4ku1LBIUNlHMHUDUmwaokVryHsak2cpzNKJ7BEknMZOydYGF9vmxtj-QKY7_5_d3bx2D-t_9v-39z339VX_V_f_9_n_f__9_3-_v_9_____-_Df___AoAAWAgQACxAAwAHgAQAAqAB0AGgAOoAewA_gCFAEOAI2ASMApoB8wEaAK8AYEA8QB7AD4AH4ARIAmwBOAFIANEAa0A3wBxQDzAHvAP0AgIBAgCDQEsAJhATYAngBVICsAFpALkAX8AxQBlQDRAGtAO0AfcBBACGQEVAI-ASSAk4BMIC3gFyALmAYUAyYBq4D4gIFAQQAgyBDoCJQEXgI1ATCAm0BPgChAFHAKoAWEAswBbAC6wGBAMKAY0AyQBmgDZgHDAN-AdIA7IB4gDzAHtgPjAfQBAAKhAqYCtgFcALLAW0Au4BgQDCgGVANqAbwA4wB1gDwAHkAPUAe4A-gCAQEDgIZAQ2AiYBFYCMAEcgJEASYAlgBMoChQFGAKRAVCAq4BYoCzwFpgLXAXAAucBdQC8gGFAMSAZUA0EBowDTgG3ANyAb0A6YB3gDwgHnAPSAe6A-gB9gD9AIBAQIAgkBBoCFQEPgIjARYAjMBIACRQEmAJcATmAnsBPoCkQFPAKwAV0AsYBaAC3AF0gL6AX6AwUBh4DIgGTgMxAZiAzUBnQDPgGhANHAakA1oBtIDcgG9gN8AcCA4YBxADkgHKAOdAc-A6gB3QDyAHsgPcAfaA_QB_wEBAIEgQPAgoBBoCI4ETwIqARdAjCBGMCNwEfQJAgSKAkqBJ4CUoEvQJgATGAmcBNECagE5AJ3gT0An2BP0ChQFDgKLAUeApIBTACnwFRAKmAVQArIBXQCwQFiALRAWkAtgBcAC5gF3gLyAX4AxgBjgDJAGXgM0AZ4A0QBpwDVgGzANxAbmA3cBvgDgQHDAONAckA5sBzwDoQHVAO0Ad6A8UB5AD0QHqgPeAfAA-gB-AD9QIAgQLAgeBBICDwEIAISAQqAhkBDgCHgERgIpARcAjEBGoCNQEcAI7gR-Aj-BIACSYElAJMAS4AmsBOsCfQFAgKKAUaApMBSwCmQFPgKiAVKArEBW4CvQFggLFAWgAt8BcwC6gF6AL4AYAAwcBhADCwGHgMVAY0AyEBkgDKQGWAM0AZwAz0BnwDRQGjgNMAacA1IBrADXwGxAN4Ab4A4QBxgDkAHKAOeAdOA6cB1wDsgHcgO9AfEA-YB9ID7QH4AP0AgEBAkCBwEFgINAQkAhgBDICHAEPgIhARKAiwBGACMAEZgI0ARyAj8BIACSQEoAJTAS4AmgBOYCfAE_gKDAUYAowBSYCmQFRAKlAVaAroBYQCzQFqgLdAXIAugBegC-QF_gMGAYcAxkBkQDKwGaANFAaWA1sBvADigHQAOqAdgA7kB4IDywHoAPXAfIBAAA.f_gAAAAAAAAA', domain='.firmy.cz')
    session.cookies.set('euconsent-v2', 'CPyeC4APyeC4AAHABBENDBCgAP_AAH_AACiQJNNd_H__bW9r8X7_aft0eY1P9_j77uQzDhfNk-8F3L_W_LwX_2E7NF36tq4KmR4ku1LBIUNlHMHUDUmwaokVryHsak2cpzNKJ7BEknMZOydYGF9vmxtj-QKY7_5_d3bx2D-t_9v-39z339VX_V_f_9_n_f__9_3-_v_9_____-_Df___AoAAWAgQACxAAwAHgAQAAqAB0AGgAOoAewA_gCFAEOAI2ASMApoB8wEaAK8AYEA8QB7AD4AH4ARIAmwBOAFIANEAa0A3wBxQDzAHvAP0AgIBAgCDQEsAJhATYAngBVICsAFpALkAX8AxQBlQDRAGtAO0AfcBBACGQEVAI-ASSAk4BMIC3gFyALmAYUAyYBq4D4gIFAQQAgyBDoCJQEXgI1ATCAm0BPgChAFHAKoAWEAswBbAC6wGBAMKAY0AyQBmgDZgHDAN-AdIA7IB4gDzAHtgPjAfQBAAKhAqYCtgFcALLAW0Au4BgQDCgGVANqAbwA4wB1gDwAHkAPUAe4A-gCAQEDgIZAQ2AiYBFYCMAEcgJEASYAlgBMoChQFGAKRAVCAq4BYoCzwFpgLXAXAAucBdQC8gGFAMSAZUA0EBowDTgG3ANyAb0A6YB3gDwgHnAPSAe6A-gB9gD9AIBAQIAgkBBoCFQEPgIjARYAjMBIACRQEmAJcATmAnsBPoCkQFPAKwAV0AsYBaAC3AF0gL6AX6AwUBh4DIgGTgMxAZiAzUBnQDPgGhANHAakA1oBtIDcgG9gN8AcCA4YBxADkgHKAOdAc-A6gB3QDyAHsgPcAfaA_QB_wEBAIEgQPAgoBBoCI4ETwIqARdAjCBGMCNwEfQJAgSKAkqBJ4CUoEvQJgATGAmcBNECagE5AJ3gT0An2BP0ChQFDgKLAUeApIBTACnwFRAKmAVQArIBXQCwQFiALRAWkAtgBcAC5gF3gLyAX4AxgBjgDJAGXgM0AZ4A0QBpwDVgGzANxAbmA3cBvgDgQHDAONAckA5sBzwDoQHVAO0Ad6A8UB5AD0QHqgPeAfAA-gB-AD9QIAgQLAgeBBICDwEIAISAQqAhkBDgCHgERgIpARcAjEBGoCNQEcAI7gR-Aj-BIACSYElAJMAS4AmsBOsCfQFAgKKAUaApMBSwCmQFPgKiAVKArEBW4CvQFggLFAWgAt8BcwC6gF6AL4AYAAwcBhADCwGHgMVAY0AyEBkgDKQGWAM0AZwAz0BnwDRQGjgNMAacA1IBrADXwGxAN4Ab4A4QBxgDkAHKAOeAdOA6cB1wDsgHcgO9AfEA-YB9ID7QH4AP0AgEBAkCBwEFgINAQkAhgBDICHAEPgIhARKAiwBGACMAEZgI0ARyAj8BIACSQEoAJTAS4AmgBOYCfAE_gKDAUYAowBSYCmQFRAKlAVaAroBYQCzQFqgLdAXIAugBegC-QF_gMGAYcAxkBkQDKwGaANFAaWA1sBvADigHQAOqAdgA7kB4IDywHoAPXAfIBAAA.f_gAAAAAAAAA', domain='.seznam.cz')
    
    return session


def random_delay():
    """Add random delay between requests to be polite."""
    time.sleep(random.uniform(MIN_DELAY, MAX_DELAY))


def fetch_page(session, url, retries=3):
    """Fetch a page with retry logic."""
    for attempt in range(retries):
        try:
            response = session.get(url, timeout=30, allow_redirects=True)
            
            # Check if we hit a consent page
            if 'cmp.seznam.cz' in response.url or 'nastaveni-souhlasu' in response.url:
                print(f"  Warning: Consent page redirect, retrying with different approach...")
                # Try direct request without following redirects initially
                time.sleep(2)
                continue
            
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


def extract_json_ld_from_listing(html):
    """Extract JSON-LD data from listing page articles."""
    soup = BeautifulSoup(html, 'lxml')
    businesses = []
    
    # Find all article elements with premiseBox class
    articles = soup.find_all('article', class_='premiseBox')
    
    for article in articles:
        # Find JSON-LD script in article
        script = article.find('script', type='application/ld+json')
        if script:
            try:
                data = json.loads(script.string)
                if data.get('@type') == 'LocalBusiness':
                    business = extract_business_from_jsonld(data)
                    
                    # Also extract detail URL from article
                    link = article.find('a', class_='titleLinkOverlay')
                    if link and link.get('href'):
                        business['detail_url'] = urljoin('https://www.firmy.cz', link['href'])
                    
                    # Extract premise ID from data attribute
                    premise_id = article.get('data-dot-data')
                    if premise_id:
                        try:
                            premise_data = json.loads(premise_id)
                            business['premise_id'] = premise_data.get('premise-id', '')
                        except:
                            pass
                    
                    businesses.append(business)
            except json.JSONDecodeError as e:
                print(f"    JSON decode error: {e}")
                continue
    
    # If no articles found, try alternative structure
    if not businesses:
        # Look for JSON-LD scripts anywhere in page
        scripts = soup.find_all('script', type='application/ld+json')
        for script in scripts:
            try:
                data = json.loads(script.string)
                if data.get('@type') == 'LocalBusiness':
                    business = extract_business_from_jsonld(data)
                    if business.get('name'):
                        businesses.append(business)
            except json.JSONDecodeError:
                continue
    
    return businesses


def extract_business_from_jsonld(data):
    """Extract business info from JSON-LD data."""
    business = {
        'name': data.get('name', ''),
        'description': data.get('description', ''),
        'telephone': data.get('telephone', ''),
        'firmy_url': data.get('url', ''),
        'image': data.get('image', ''),
    }
    
    # Extract address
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
    
    # Extract geo coordinates
    geo = data.get('geo', {})
    if geo:
        business['latitude'] = geo.get('latitude', '')
        business['longitude'] = geo.get('longitude', '')
    
    # Extract rating
    rating = data.get('aggregateRating', {})
    if rating:
        business['rating_value'] = rating.get('ratingValue', '')
        business['rating_count'] = rating.get('ratingCount', '')
    
    # Extract website from sameAs
    same_as = data.get('sameAs', [])
    if same_as:
        if isinstance(same_as, list):
            for url in same_as:
                if 'firmy.cz' not in url:
                    business['website'] = url
                    break
        elif isinstance(same_as, str) and 'firmy.cz' not in same_as:
            business['website'] = same_as
    
    return business


def get_total_pages(html):
    """Extract total number of pages from listing page."""
    soup = BeautifulSoup(html, 'lxml')
    max_page = 1
    
    # Look for pagination links
    # Pattern 1: Look for numbered page links
    page_links = soup.find_all('a', href=re.compile(r'[?&]page=\d+'))
    for link in page_links:
        href = link.get('href', '')
        match = re.search(r'[?&]page=(\d+)', href)
        if match:
            page_num = int(match.group(1))
            if page_num > max_page:
                max_page = page_num
    
    # Pattern 2: Look for pagination text like "1 2 3 ... 45"
    pagination_div = soup.find('div', class_=re.compile(r'pagination'))
    if pagination_div:
        page_nums = re.findall(r'\b(\d+)\b', pagination_div.get_text())
        for num_str in page_nums:
            try:
                num = int(num_str)
                if num > max_page and num < 1000:  # Sanity check
                    max_page = num
            except ValueError:
                continue
    
    # Pattern 3: Look for "Zobrazujeme výsledky X-Y z celkem Z"
    result_text = soup.get_text()
    match = re.search(r'z celkem\s+(\d[\d\s]*)', result_text)
    if match:
        total_str = match.group(1).replace(' ', '')
        try:
            total = int(total_str)
            # Assume ~15 results per page
            estimated_pages = (total // 15) + 1
            if estimated_pages > max_page:
                max_page = estimated_pages
        except ValueError:
            pass
    
    return max_page


def scrape_listing_page(session, url):
    """Scrape a single listing page and return businesses."""
    html = fetch_page(session, url)
    if not html:
        return [], 1
    
    businesses = extract_json_ld_from_listing(html)
    total_pages = get_total_pages(html)
    
    return businesses, total_pages


def scrape_detail_page(session, url):
    """Scrape detail page for additional information (email, IČO, etc.)."""
    html = fetch_page(session, url)
    if not html:
        return {}
    
    soup = BeautifulSoup(html, 'lxml')
    details = {}
    
    # ===== EXTRACT EMAIL =====
    # Method 1: Look for email link with data-dot attribute
    email_link = soup.find('a', {'data-dot': 'e-mail'})
    if email_link:
        href = email_link.get('href', '')
        if href.startswith('mailto:'):
            details['email'] = href.replace('mailto:', '').strip()
        else:
            details['email'] = email_link.get_text(strip=True)
    
    # Method 2: Look in detailEmail div
    if not details.get('email'):
        email_div = soup.find('div', class_='detailEmail')
        if email_div:
            email_a = email_div.find('a')
            if email_a:
                href = email_a.get('href', '')
                if href.startswith('mailto:'):
                    details['email'] = href.replace('mailto:', '').strip()
                else:
                    details['email'] = email_a.get_text(strip=True)
    
    # Method 3: Search for any mailto link
    if not details.get('email'):
        mailto_links = soup.find_all('a', href=re.compile(r'^mailto:'))
        for link in mailto_links:
            email = link.get('href', '').replace('mailto:', '').strip()
            if email and '@' in email:
                details['email'] = email
                break
    
    # ===== EXTRACT IČO =====
    # Method 1: Look for IČO in text near "více informací" link
    page_text = soup.get_text()
    ico_patterns = [
        r'IČO[:\s]*(\d{8})',
        r'IČ[:\s]*(\d{8})',
        r'IČO[:\s]*(\d{7})',
        r'IČ[:\s]*(\d{7})',
    ]
    for pattern in ico_patterns:
        match = re.search(pattern, page_text, re.IGNORECASE)
        if match:
            details['ico'] = match.group(1)
            break
    
    # Method 2: Look in structured contact sections
    if not details.get('ico'):
        contact_divs = soup.find_all('div', class_='contact')
        for div in contact_divs:
            text = div.get_text()
            if 'IČO' in text or 'IČ' in text:
                match = re.search(r'(\d{7,8})', text)
                if match:
                    details['ico'] = match.group(1)
                    break
    
    # ===== EXTRACT DATOVÁ SCHRÁNKA =====
    ds_patterns = [
        r'[Dd]atová schránka[:\s]*([a-z0-9]{7})',
        r'DS[:\s]*([a-z0-9]{7})',
    ]
    for pattern in ds_patterns:
        match = re.search(pattern, page_text)
        if match:
            details['datova_schranka'] = match.group(1)
            break
    
    # ===== EXTRACT WEBSITE =====
    # Look for website link
    web_link = soup.find('a', {'data-dot': 'web'})
    if web_link:
        details['website'] = web_link.get('href', '') or web_link.get_text(strip=True)
    
    # Alternative: look for external links
    if not details.get('website'):
        web_div = soup.find('div', class_=re.compile(r'valueWeb|web'))
        if web_div:
            a = web_div.find('a')
            if a:
                details['website'] = a.get('href', '')
    
    # ===== EXTRACT PHONE (if not from JSON-LD) =====
    phone_link = soup.find('a', {'data-dot': 'phone'})
    if phone_link:
        details['telephone'] = phone_link.get_text(strip=True)
    
    # ===== EXTRACT FULL ADDRESS =====
    addr_div = soup.find('div', class_='valueAddress')
    if addr_div:
        details['full_address_detail'] = addr_div.get_text(strip=True)
    
    # ===== EXTRACT MOBILE =====
    mobile_match = re.search(r'Mobil[:\s]*([\+\d\s]+)', page_text)
    if mobile_match:
        details['mobile'] = mobile_match.group(1).strip()
    
    # ===== EXTRACT CATEGORIES =====
    categories = []
    cat_section = soup.find('div', class_='detailTopCategories')
    if cat_section:
        cat_links = cat_section.find_all('a')
        for link in cat_links:
            cat_text = link.get_text(strip=True)
            if cat_text:
                categories.append(cat_text)
    if categories:
        details['categories'] = '; '.join(categories)
    
    # ===== EXTRACT OPENING HOURS =====
    hours_section = soup.find('h2', class_=re.compile(r'labelOpeningTime'))
    if hours_section:
        parent = hours_section.find_parent('div')
        if parent:
            details['opening_hours'] = parent.get_text(strip=True)
    
    # ===== EXTRACT FULL DESCRIPTION =====
    desc_div = soup.find('div', class_='detailDescription')
    if desc_div:
        details['full_description'] = desc_div.get_text(strip=True)
    
    return details


def scrape_category(session, category_url, existing_urls=set()):
    """Scrape all pages of a category."""
    print(f"\n{'='*60}")
    print(f"Scraping category: {category_url}")
    print('='*60)
    
    all_businesses = []
    
    # Get first page to determine pagination
    print("Fetching first page to check pagination...")
    html = fetch_page(session, category_url)
    if not html:
        print("Failed to fetch category page")
        return all_businesses
    
    businesses, total_pages = scrape_listing_page(session, category_url)
    
    # Add businesses from first page
    new_count = 0
    for b in businesses:
        url = b.get('detail_url') or b.get('firmy_url')
        if url and url not in existing_urls:
            all_businesses.append(b)
            existing_urls.add(url)
            new_count += 1
    
    print(f"Found {len(businesses)} businesses on page 1 ({new_count} new)")
    print(f"Total pages: {total_pages}")
    
    # Scrape remaining pages
    consecutive_empty = 0
    for page_num in range(2, total_pages + 1):
        random_delay()
        
        # Construct page URL
        if '?' in category_url:
            page_url = f"{category_url}&page={page_num}"
        else:
            page_url = f"{category_url}?page={page_num}"
        
        print(f"Fetching page {page_num}/{total_pages}...")
        
        html = fetch_page(session, page_url)
        if not html:
            consecutive_empty += 1
            if consecutive_empty >= 3:
                print("  3 consecutive failures, stopping pagination")
                break
            continue
        
        businesses = extract_json_ld_from_listing(html)
        
        # Add new businesses only
        new_count = 0
        for b in businesses:
            url = b.get('detail_url') or b.get('firmy_url')
            if url and url not in existing_urls:
                all_businesses.append(b)
                existing_urls.add(url)
                new_count += 1
        
        print(f"  Found {len(businesses)} businesses, {new_count} new")
        
        # Reset counter if we got results
        if len(businesses) > 0:
            consecutive_empty = 0
        else:
            consecutive_empty += 1
            if consecutive_empty >= 3:
                print("  No businesses found for 3 pages, stopping pagination")
                break
    
    print(f"\nTotal unique businesses from this category: {len(all_businesses)}")
    return all_businesses


def enrich_with_details(session, businesses):
    """Enrich business data by visiting detail pages."""
    print(f"\n{'='*60}")
    print(f"Enriching {len(businesses)} businesses with detail page data...")
    print('='*60)
    
    for i, business in enumerate(tqdm(businesses, desc="Fetching details")):
        detail_url = business.get('detail_url') or business.get('firmy_url')
        
        if detail_url:
            random_delay()
            details = scrape_detail_page(session, detail_url)
            
            # Merge details with business data (don't overwrite existing values)
            for key, value in details.items():
                if value and (key not in business or not business[key]):
                    business[key] = value
        
        # Save checkpoint every 50 businesses
        if (i + 1) % 50 == 0:
            save_checkpoint(businesses, i + 1)
    
    return businesses


def save_checkpoint(businesses, count):
    """Save checkpoint to allow resuming."""
    checkpoint = {
        'count': count,
        'businesses': businesses
    }
    with open(CHECKPOINT_FILE, 'w', encoding='utf-8') as f:
        json.dump(checkpoint, f, ensure_ascii=False, indent=2)
    print(f"\n  Checkpoint saved at {count} businesses")


def load_checkpoint():
    """Load checkpoint if exists."""
    if os.path.exists(CHECKPOINT_FILE):
        try:
            with open(CHECKPOINT_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except json.JSONDecodeError:
            return None
    return None


def save_to_csv(businesses, filename):
    """Save businesses to CSV file."""
    # Define column order for clean output
    columns = [
        'name',
        'email',
        'telephone',
        'mobile',
        'website',
        'ico',
        'datova_schranka',
        'street_address',
        'address_locality',
        'postal_code',
        'full_address',
        'full_address_detail',
        'description',
        'full_description',
        'categories',
        'rating_value',
        'rating_count',
        'latitude',
        'longitude',
        'opening_hours',
        'detail_url',
        'firmy_url',
        'image',
        'source_category',
        'premise_id',
    ]
    
    # Ensure all columns exist
    for b in businesses:
        for col in columns:
            if col not in b:
                b[col] = ''
    
    df = pd.DataFrame(businesses)
    
    # Reorder columns (only include existing ones)
    existing_cols = [c for c in columns if c in df.columns]
    other_cols = [c for c in df.columns if c not in columns]
    df = df[existing_cols + other_cols]
    
    # Remove duplicate columns
    df = df.loc[:, ~df.columns.duplicated()]
    
    df.to_csv(filename, index=False, encoding='utf-8-sig')
    print(f"\nSaved {len(businesses)} businesses to {filename}")


def main():
    """Main scraping function."""
    print("="*60)
    print("Firmy.cz Scraper")
    print("Scraping accounting services categories")
    print("="*60)
    
    session = get_session()
    all_businesses = []
    seen_urls = set()
    
    # Check for checkpoint
    checkpoint = load_checkpoint()
    if checkpoint:
        print(f"\nFound checkpoint with {checkpoint['count']} businesses processed")
        response = input("Resume from checkpoint? (y/n): ").strip().lower()
        if response == 'y':
            all_businesses = checkpoint['businesses']
            seen_urls = {b.get('detail_url') or b.get('firmy_url') for b in all_businesses}
            seen_urls.discard(None)
            print(f"Loaded {len(all_businesses)} businesses from checkpoint")
    
    # Scrape all categories
    for category_url in CATEGORIES:
        category_businesses = scrape_category(session, category_url, seen_urls)
        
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
    all_businesses = enrich_with_details(session, all_businesses)
    
    # Save final results
    save_to_csv(all_businesses, OUTPUT_CSV)
    
    # Clean up checkpoint and partial file
    if os.path.exists(CHECKPOINT_FILE):
        os.remove(CHECKPOINT_FILE)
    partial_file = OUTPUT_CSV.replace('.csv', '_partial.csv')
    if os.path.exists(partial_file):
        os.remove(partial_file)
    
    print("\n" + "="*60)
    print("Scraping complete!")
    print(f"Output saved to: {OUTPUT_CSV}")
    print("="*60)
    
    # Show sample
    if all_businesses:
        print("\nSample data (first business):")
        sample = all_businesses[0]
        for key in ['name', 'email', 'telephone', 'ico', 'website', 'full_address']:
            print(f"  {key}: {sample.get(key, 'N/A')}")


if __name__ == '__main__':
    main()
