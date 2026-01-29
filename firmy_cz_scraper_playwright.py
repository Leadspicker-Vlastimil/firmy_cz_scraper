#!/usr/bin/env python3
"""
Firmy.cz Scraper using Playwright
Scrapes business listings from firmy.cz accounting categories.
Handles cookie consent popups automatically.

Usage:
    pip3 install playwright pandas tqdm
    python3 -m playwright install chromium
    python3 firmy_cz_scraper_playwright.py
"""

import asyncio
import json
import pandas as pd
import re
import os
from tqdm import tqdm
from urllib.parse import urljoin
import random

try:
    from playwright.async_api import async_playwright, TimeoutError as PlaywrightTimeout
except ImportError:
    print("Please install playwright: pip3 install playwright")
    print("Then run: python3 -m playwright install chromium")
    exit(1)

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

# Rate limiting (seconds between requests)
MIN_DELAY = 1.0
MAX_DELAY = 2.0


def random_delay():
    """Random delay between requests."""
    return random.uniform(MIN_DELAY, MAX_DELAY)


async def safe_goto(page, url, max_retries=3):
    """Navigate to URL with consent handling and retries."""
    for attempt in range(max_retries):
        try:
            # Navigate to URL
            response = await page.goto(url, timeout=60000, wait_until='domcontentloaded')
            await asyncio.sleep(1)
            
            # Check if we're on consent page
            if 'cmp.seznam.cz' in page.url or 'nastaveni-souhlasu' in page.url:
                print(f"    Handling consent page (attempt {attempt + 1})...")
                
                # Try to click consent button
                for btn_text in ['Souhlasím', 'Přijmout vše', 'Povolit vše', 'Přijmout']:
                    try:
                        btn = page.locator(f'button:has-text("{btn_text}")').first
                        if await btn.is_visible(timeout=2000):
                            await btn.click()
                            # Wait for navigation after consent
                            try:
                                await page.wait_for_url(lambda u: 'firmy.cz' in u and 'cmp.seznam.cz' not in u, timeout=15000)
                            except:
                                await asyncio.sleep(3)
                            break
                    except Exception:
                        continue
            
            # Check if we're now on the correct page
            if 'firmy.cz' in page.url and 'cmp.seznam.cz' not in page.url:
                await page.wait_for_load_state('networkidle', timeout=30000)
                return True
            
        except PlaywrightTimeout as e:
            print(f"    Timeout on attempt {attempt + 1}: {e}")
        except Exception as e:
            print(f"    Error on attempt {attempt + 1}: {e}")
        
        await asyncio.sleep(2)
    
    return False


async def extract_businesses_from_page(page):
    """Extract business data from current page using JavaScript."""
    try:
        businesses = await page.evaluate('''() => {
            const businesses = [];
            const articles = document.querySelectorAll('article.premiseBox');
            
            articles.forEach(article => {
                const business = {};
                
                // Extract JSON-LD data
                const script = article.querySelector('script[type="application/ld+json"]');
                if (script) {
                    try {
                        const data = JSON.parse(script.textContent);
                        if (data['@type'] === 'LocalBusiness') {
                            business.name = data.name || '';
                            business.description = data.description || '';
                            business.telephone = data.telephone || '';
                            business.firmy_url = data.url || '';
                            business.image = data.image || '';
                            
                            // Address
                            if (data.address) {
                                business.street_address = data.address.streetAddress || '';
                                business.address_locality = data.address.addressLocality || '';
                                business.postal_code = data.address.postalCode || '';
                                business.address_country = data.address.addressCountry || '';
                            }
                            
                            // Geo
                            if (data.geo) {
                                business.latitude = data.geo.latitude || '';
                                business.longitude = data.geo.longitude || '';
                            }
                            
                            // Rating
                            if (data.aggregateRating) {
                                business.rating_value = data.aggregateRating.ratingValue || '';
                                business.rating_count = data.aggregateRating.ratingCount || '';
                            }
                            
                            // Website from sameAs
                            if (data.sameAs) {
                                const urls = Array.isArray(data.sameAs) ? data.sameAs : [data.sameAs];
                                for (const url of urls) {
                                    if (!url.includes('firmy.cz')) {
                                        business.website = url;
                                        break;
                                    }
                                }
                            }
                        }
                    } catch (e) {
                        console.error('JSON parse error:', e);
                    }
                }
                
                // Extract detail URL
                const link = article.querySelector('a.titleLinkOverlay');
                if (link) {
                    business.detail_url = link.href;
                }
                
                // Extract premise ID
                const premiseData = article.getAttribute('data-dot-data');
                if (premiseData) {
                    try {
                        const pData = JSON.parse(premiseData);
                        business.premise_id = pData['premise-id'] || '';
                    } catch (e) {}
                }
                
                if (business.name || business.detail_url) {
                    businesses.push(business);
                }
            });
            
            return businesses;
        }''')
        return businesses
    except Exception as e:
        print(f"    Error extracting businesses: {e}")
        return []


async def get_total_pages(page):
    """Get total number of pages from pagination."""
    try:
        total = await page.evaluate('''() => {
            let maxPage = 1;
            const itemsPerPage = 15;
            const pageText = document.body.textContent;
            
            // Method 1: Look for "z celkem X nalezených" text
            const totalPatterns = [
                /z celkem\\s+(\\d[\\d\\s\\u00a0]*)\\s*nalezen/i,
                /z celkem\\s+(\\d[\\d\\s\\u00a0]*)/i,
                /celkem\\s+(\\d[\\d\\s\\u00a0]*)\\s*firem/i,
                /(\\d[\\d\\s\\u00a0]*)\\s*nalezených/i,
            ];
            
            for (const pattern of totalPatterns) {
                const match = pageText.match(pattern);
                if (match) {
                    const total = parseInt(match[1].replace(/[\\s\\u00a0]/g, ''));
                    if (!isNaN(total)) {
                        const estimated = Math.ceil(total / itemsPerPage);
                        if (estimated > maxPage) {
                            maxPage = estimated;
                            console.log('Total results:', total, 'Estimated pages:', estimated);
                        }
                        break;
                    }
                }
            }
            
            // Method 2: Look for pagination links
            const pageLinks = document.querySelectorAll('a[href*="page="]');
            pageLinks.forEach(link => {
                const match = link.href.match(/page=(\\d+)/);
                if (match) {
                    const num = parseInt(match[1]);
                    if (num > maxPage) maxPage = num;
                }
            });
            
            // Method 3: Look for pagination text
            const paginationDiv = document.querySelector('.pagination, [class*="pagination"]');
            if (paginationDiv) {
                const nums = paginationDiv.textContent.match(/\\b(\\d+)\\b/g) || [];
                nums.forEach(n => {
                    const num = parseInt(n);
                    if (num > maxPage && num < 1000) maxPage = num;
                });
            }
            
            return maxPage;
        }''')
        return total
    except Exception as e:
        print(f"    Error getting pagination: {e}")
        return 1


async def extract_detail_info(page):
    """Extract detailed information from a detail page."""
    try:
        details = await page.evaluate('''() => {
            const details = {};
            const pageText = document.body.textContent;
            
            // Email - multiple methods
            let emailLink = document.querySelector('a[data-dot="e-mail"]');
            if (!emailLink) emailLink = document.querySelector('a[href^="mailto:"]');
            if (emailLink) {
                const href = emailLink.href || '';
                details.email = href.replace('mailto:', '').trim();
            }
            
            // IČO
            const icoPatterns = [
                /IČO[:\\s]*(\\d{8})/i,
                /IČ[:\\s]*(\\d{8})/i,
                /IČO[:\\s]*(\\d{7})/i,
            ];
            for (const pattern of icoPatterns) {
                const match = pageText.match(pattern);
                if (match) {
                    details.ico = match[1];
                    break;
                }
            }
            
            // Datová schránka
            const dsMatch = pageText.match(/[Dd]atová schránka[:\\s]*([a-z0-9]{7})/);
            if (dsMatch) {
                details.datova_schranka = dsMatch[1];
            }
            
            // Website
            const webLink = document.querySelector('a[data-dot="web"]');
            if (webLink) {
                details.website = webLink.href || webLink.textContent.trim();
            }
            
            // Mobile
            const mobileMatch = pageText.match(/Mobil[:\\s]*([\\+\\d\\s]+)/);
            if (mobileMatch) {
                details.mobile = mobileMatch[1].trim();
            }
            
            // Full address
            const addrDiv = document.querySelector('.valueAddress, [class*="Address"]');
            if (addrDiv) {
                details.full_address_detail = addrDiv.textContent.trim();
            }
            
            // Categories
            const catSection = document.querySelector('.detailTopCategories');
            if (catSection) {
                const cats = Array.from(catSection.querySelectorAll('a')).map(a => a.textContent.trim());
                if (cats.length) {
                    details.categories = cats.join('; ');
                }
            }
            
            // Full description
            const descDiv = document.querySelector('.detailDescription, [class*="description"]');
            if (descDiv) {
                details.full_description = descDiv.textContent.trim();
            }
            
            return details;
        }''')
        return details
    except Exception as e:
        print(f"    Error extracting details: {e}")
        return {}


async def scrape_category(page, category_url, existing_urls):
    """Scrape all pages of a category."""
    print(f"\n{'='*60}")
    print(f"Scraping category: {category_url}")
    print('='*60)
    
    all_businesses = []
    
    # Navigate to first page
    print("Fetching first page...")
    if not await safe_goto(page, category_url):
        print("Failed to load category page")
        return all_businesses
    
    # Extract businesses from first page
    businesses = await extract_businesses_from_page(page)
    total_pages = await get_total_pages(page)
    
    # Add unique businesses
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
        await asyncio.sleep(random_delay())
        
        # Construct page URL
        if '?' in category_url:
            page_url = f"{category_url}&page={page_num}"
        else:
            page_url = f"{category_url}?page={page_num}"
        
        print(f"Fetching page {page_num}/{total_pages}...")
        
        if not await safe_goto(page, page_url):
            consecutive_empty += 1
            if consecutive_empty >= 3:
                print("  3 consecutive failures, stopping")
                break
            continue
        
        businesses = await extract_businesses_from_page(page)
        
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
                print("  No businesses found for 3 pages, stopping")
                break
    
    print(f"\nTotal unique businesses from this category: {len(all_businesses)}")
    return all_businesses


async def enrich_with_details(page, businesses):
    """Enrich business data by visiting detail pages."""
    print(f"\n{'='*60}")
    print(f"Enriching {len(businesses)} businesses with detail page data...")
    print('='*60)
    
    for i, business in enumerate(tqdm(businesses, desc="Fetching details")):
        detail_url = business.get('detail_url') or business.get('firmy_url')
        
        if detail_url:
            await asyncio.sleep(random_delay())
            
            if await safe_goto(page, detail_url, max_retries=2):
                details = await extract_detail_info(page)
                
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
    tqdm.write(f"  Checkpoint saved at {count} businesses")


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
        
        # Build full address if not present
        if not b.get('full_address'):
            addr_parts = [
                b.get('street_address', ''),
                b.get('postal_code', ''),
                b.get('address_locality', '')
            ]
            b['full_address'] = ', '.join(p for p in addr_parts if p)
    
    df = pd.DataFrame(businesses)
    
    # Reorder columns
    existing_cols = [c for c in columns if c in df.columns]
    other_cols = [c for c in df.columns if c not in columns]
    df = df[existing_cols + other_cols]
    
    # Remove duplicate columns
    df = df.loc[:, ~df.columns.duplicated()]
    
    df.to_csv(filename, index=False, encoding='utf-8-sig')
    print(f"\nSaved {len(businesses)} businesses to {filename}")


async def main():
    """Main scraping function."""
    print("="*60)
    print("Firmy.cz Scraper (Playwright)")
    print("Scraping accounting services categories")
    print("="*60)
    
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
    
    async with async_playwright() as p:
        # Launch browser
        browser = await p.chromium.launch(
            headless=True,  # Set to False to see the browser
            args=['--disable-blink-features=AutomationControlled']
        )
        
        # Create context with realistic settings
        context = await browser.new_context(
            viewport={'width': 1920, 'height': 1080},
            user_agent='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
            locale='cs-CZ',
        )
        
        # Create a single page to reuse
        page = await context.new_page()
        
        try:
            # Scrape all categories
            for category_url in CATEGORIES:
                category_businesses = await scrape_category(page, category_url, seen_urls)
                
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
            all_businesses = await enrich_with_details(page, all_businesses)
            
        finally:
            await page.close()
            await context.close()
            await browser.close()
    
    # Save final results
    save_to_csv(all_businesses, OUTPUT_CSV)
    
    # Clean up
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
    asyncio.run(main())
