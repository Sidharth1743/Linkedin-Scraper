# app.py
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from playwright.sync_api import sync_playwright
import json
import time
import random
import os
import re
import csv
from pathlib import Path
from datetime import datetime, timedelta
from dotenv import load_dotenv
from dataclasses import dataclass, asdict
from typing import List, Optional, Dict
import hashlib
import threading
from dateutil.relativedelta import relativedelta
load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "default_secret_key")

@dataclass
class LinkedInPost:
    """Enhanced data structure for LinkedIn post information"""
    post_id: Optional[str] = None
    author_name: Optional[str] = None
    author_username: Optional[str] = None
    author_title: Optional[str] = None
    author_profile_url: Optional[str] = None
    post_text: Optional[str] = None
    post_date: Optional[str] = None
    post_date_raw: Optional[str] = None
    estimated_post_date: Optional[str] = None
    post_url: Optional[str] = None
    likes_count: Optional[str] = None
    comments_count: Optional[str] = None
    reposts_count: Optional[str] = None
    post_type: Optional[str] = None
    has_image: bool = False
    has_video: bool = False
    feed_post_number: Optional[str] = None
    in_date_range: bool = False
    scraped_at: Optional[str] = None

class EnhancedDateRangeManager:
    def __init__(self):
        self.current_date = datetime.now().date()
    
    def parse_date_range(self, date_range_input):
        """Parse date range input like '25.09.2025 - 28.09.2025'"""
        if not date_range_input:
            return None, None
        
        parts = [part.strip() for part in date_range_input.split('-')]
        
        if len(parts) != 2:
            return None, None
        
        try:
            # Parse start date
            start_parts = parts[0].split('.')
            if len(start_parts) == 3:
                start_day, start_month, start_year = map(int, start_parts)
                start_date = datetime(start_year, start_month, start_day).date()
            else:
                return None, None
            
            # Parse end date
            end_parts = parts[1].split('.')
            if len(end_parts) == 3:
                end_day, end_month, end_year = map(int, end_parts)
                end_date = datetime(end_year, end_month, end_day).date()
            else:
                return None, None
            
            if start_date > end_date:
                start_date, end_date = end_date, start_date
            
            return start_date, end_date
            
        except ValueError:
            return None, None
    
    def extract_time_from_linkedin_text(self, text):
        """Extract time info from LinkedIn's full text format"""
        if not text:
            return None
        
        # Clean the text
        text = text.lower().strip()
        
        # Handle "now" cases
        if 'now' in text or 'just now' in text:
            return 'now'
        
        # Pattern matching for different LinkedIn formats
        patterns = [
            # "1d • 1 day ago • Visible..." -> "1d"
            r'(\d+[a-z]+)\s*•',
            # "1 day ago" -> "1d"  
            r'(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago',
            # "1d" at start
            r'^(\d+[a-z]+)',
            # "Edited • 1 week ago" -> "1w"
            r'(\d+)\s+(week|day|month|year)s?\s+ago',
            # Direct patterns like "1w", "2d"
            r'(\d+[hdwmy])\b'
        ]
        
        for pattern in patterns:
            match = re.search(pattern, text)
            if match:
                if len(match.groups()) == 2:
                    # Format: "1 day ago" -> "1d"
                    number = match.group(1)
                    unit = match.group(2)
                    
                    # Convert unit to short form
                    unit_mapping = {
                        'second': 's', 'minute': 'm', 'hour': 'h',
                        'day': 'd', 'week': 'w', 'month': 'mo', 'year': 'yr'
                    }
                    
                    short_unit = unit_mapping.get(unit, unit[0])
                    result = f"{number}{short_unit}"
                    return result
                else:
                    # Direct format like "1d"
                    result = match.group(1)
                    return result
        
        return None
    
    def linkedin_time_to_date(self, linkedin_time_str):
        """Convert LinkedIn time format to actual date"""
        if not linkedin_time_str:
            return None
        
        # First extract the actual time part
        time_part = self.extract_time_from_linkedin_text(linkedin_time_str)
        if not time_part:
            return None
        
        time_part = time_part.lower()
        
        # Handle "now"
        if time_part == 'now':
            return self.current_date
        
        # Extract number and unit
        match = re.match(r'^(\d+)([a-zA-Z]+)$', time_part)
        if not match:
            return None
        
        number = int(match.group(1))
        unit = match.group(2)
        
        # Calculate the date
        try:
            if unit in ['s', 'sec']:
                return self.current_date
            elif unit in ['m', 'min']:
                return self.current_date
            elif unit in ['h', 'hr', 'hrs']:
                hours_delta = timedelta(hours=number)
                result_date = (datetime.now() - hours_delta).date()
                return result_date
            elif unit in ['d', 'day']:
                days_delta = timedelta(days=number)
                result_date = self.current_date - days_delta
                return result_date
            elif unit in ['w', 'week']:
                weeks_delta = timedelta(weeks=number)
                result_date = self.current_date - weeks_delta
                return result_date
            elif unit in ['mo', 'month']:
                result_date = self.current_date - relativedelta(months=number)
                return result_date
            elif unit in ['yr', 'year']:
                result_date = self.current_date - relativedelta(years=number)
                return result_date
            else:
                return None
                
        except Exception as e:
            return None
    
    def is_date_in_range(self, post_date, start_date, end_date):
        """Check if a post date falls within the specified range"""
        if not post_date or not start_date or not end_date:
            return False
        
        is_in_range = start_date <= post_date <= end_date
        return is_in_range
    
    def should_stop_scrolling(self, recent_post_dates, start_date, end_date, min_posts_to_check=5):
        """Determine if we should stop scrolling"""
        if not recent_post_dates or len(recent_post_dates) < min_posts_to_check:
            return False
        
        if not start_date or not end_date:
            return False
        
        # Check the last N posts
        recent_valid_dates = [d for d in recent_post_dates[-min_posts_to_check:] if d]
        
        if len(recent_valid_dates) < min_posts_to_check:
            return False
        
        # Only stop if ALL recent posts are older than our start date
        all_older = all(post_date < start_date for post_date in recent_valid_dates)
        
        if all_older:
            print(f"    🛑 Stop condition met: All recent posts ({[str(d) for d in recent_valid_dates]}) are older than {start_date}")
        
        return all_older

class LinkedInUserManager:
    def __init__(self):
        self.users_file = Path("linkedin_users.txt")
    
    def extract_username(self, user_input):
        """Extract username from various LinkedIn URL formats"""
        if '/in/' in user_input:
            match = re.search(r'/in/([a-zA-Z0-9\-]+)', user_input)
            if match:
                return match.group(1)
        elif re.match(r'^[a-zA-Z0-9\-]+$', user_input):
            return user_input
        return None

class LinkedInCookieManager:
    def __init__(self, cookie_file="linkedin_cookies/linkedin_session.json"):
        self.cookie_file = Path(cookie_file)
        self.cookie_file.parent.mkdir(exist_ok=True)
    
    def save_cookies(self, context, user_agent=None):
        try:
            cookies = context.cookies()
            cookie_data = {
                "cookies": cookies,
                "saved_at": datetime.now().isoformat(),
                "expires_at": (datetime.now() + timedelta(days=7)).isoformat(),
                "user_agent": user_agent,
                "cookie_count": len(cookies)
            }
            
            with open(self.cookie_file, 'w') as f:
                json.dump(cookie_data, f, indent=2)
            
            print(f"🍪 Successfully saved {len(cookies)} cookies")
            return True
        except Exception as e:
            print(f"❌ Error saving cookies: {e}")
            return False
    
    def load_cookies(self, context):
        try:
            if not self.cookie_file.exists():
                return False
            
            with open(self.cookie_file, 'r') as f:
                cookie_data = json.load(f)
            
            expires_at_str = cookie_data.get('expires_at', '')
            if expires_at_str:
                expires_at = datetime.fromisoformat(expires_at_str)
                if datetime.now() > expires_at:
                    return False
            
            cookies = cookie_data.get('cookies', [])
            if cookies:
                context.add_cookies(cookies)
                print(f"🍪 Loaded {len(cookies)} cookies")
                return True
            return False
        except Exception as e:
            return False
    
    def is_session_valid(self, page):
        try:
            page.goto("https://www.linkedin.com/feed/", 
                     wait_until="domcontentloaded", timeout=15000)
            time.sleep(2)
            
            if 'login' in page.url.lower():
                return False
            
            auth_selectors = ['.global-nav__me', '.feed-identity-module', '.global-nav']
            for selector in auth_selectors:
                try:
                    if page.locator(selector).is_visible(timeout=3000):
                        return True
                except:
                    continue
            
            return "linkedin.com" in page.url and "login" not in page.url
        except:
            return False

class CookieUtils:
    @staticmethod
    def list_saved_sessions(cookie_dir="linkedin_cookies"):
        """List all saved cookie sessions"""
        cookie_path = Path(cookie_dir)
        if not cookie_path.exists():
            return {"error": "No cookie directory found"}
        
        cookie_files = list(cookie_path.glob("*.json"))
        if not cookie_files:
            return {"error": "No saved sessions found"}
        
        sessions = []
        for file in cookie_files:
            try:
                with open(file, 'r') as f:
                    data = json.load(f)
                    
                saved_at = data.get('saved_at', 'Unknown')
                expires_at = data.get('expires_at', 'Unknown')
                cookie_count = len(data.get('cookies', []))
                
                sessions.append({
                    "filename": file.name,
                    "saved_at": saved_at,
                    "expires_at": expires_at,
                    "cookie_count": cookie_count
                })
                
            except Exception as e:
                sessions.append({
                    "filename": file.name,
                    "error": str(e)
                })
        
        return {"sessions": sessions}
    
    @staticmethod
    def clear_all_sessions(cookie_dir="linkedin_cookies"):
        """Clear all saved sessions"""
        cookie_path = Path(cookie_dir)
        if not cookie_path.exists():
            return {"error": "No cookie directory found"}
        
        cookie_files = list(cookie_path.glob("*.json"))
        cleared = 0
        
        for file in cookie_files:
            try:
                file.unlink()
                cleared += 1
            except Exception as e:
                return {"error": f"Error deleting {file}: {e}"}
        
        return {"message": f"Cleared {cleared} session files"}
    
    @staticmethod
    def check_session_expiry(cookie_file="linkedin_cookies/linkedin_session.json"):
        """Check when current session expires"""
        cookie_path = Path(cookie_file)
        if not cookie_path.exists():
            return {"error": "No saved session found"}
        
        try:
            with open(cookie_path, 'r') as f:
                data = json.load(f)
            
            expires_at = datetime.fromisoformat(data.get('expires_at', ''))
            now = datetime.now()
            
            if now > expires_at:
                return {"status": "expired", "message": "Session expired"}
            else:
                time_left = expires_at - now
                return {
                    "status": "valid",
                    "message": f"Session valid for {time_left.days} days, {time_left.seconds // 3600} hours"
                }
                
        except Exception as e:
            return {"error": f"Error checking session: {e}"}

class FixedDateRangeLinkedInScraper:
    """Scraper with fixed date parsing logic"""
    
    def __init__(self, page, date_range_manager):
        self.page = page
        self.date_range_manager = date_range_manager
        self.all_scraped_posts = []
        self.post_hashes_seen = set()
        self.posts_scraped_total = 0
        self.start_date = None
        self.end_date = None
        self.recent_post_dates = []
        self.status_messages = []
    
    def add_status(self, message):
        """Add status message for UI updates"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.status_messages.append(f"[{timestamp}] {message}")
        print(f"[{timestamp}] {message}")
    
    def set_date_range(self, start_date, end_date):
        """Set the date range for this scraping session"""
        self.start_date = start_date
        self.end_date = end_date
        
        self.add_status(f"📅 Date range set: {start_date} to {end_date}")
        self.add_status("📊 Will collect ALL posts within this date range")
    
    def generate_post_hash(self, author_name, post_text, post_date, post_number, username):
        """Generate unique hash including username"""
        content = f"{username}|{author_name or 'unknown'}|{post_text[:100] if post_text else 'no_text'}|{post_date or 'no_date'}|{post_number or 'no_num'}"
        return hashlib.md5(content.encode()).hexdigest()
    
    def clean_text(self, text):
        """Clean and normalize extracted text"""
        if not text:
            return None
        
        text = re.sub(r'\s+', ' ', text.strip())
        text = re.sub(r'\.\.\.See more$', '', text)
        text = re.sub(r'…See more$', '', text)
        text = re.sub(r'Show less$', '', text)
        
        return text if text else None
    
    def extract_feed_post_number(self, post_container):
        """Extract the feed post number"""
        post_number = None
        
        try:
            number_selectors = [
                '.visually-hidden:has-text("Feed post number")',
                '[class*="visually-hidden"]',
                'h2.visually-hidden',
                'h3.visually-hidden'
            ]
            
            for selector in number_selectors:
                try:
                    elements = post_container.locator(selector).all()
                    for element in elements:
                        text = element.inner_text()
                        if "Feed post number" in text or "post number" in text.lower():
                            match = re.search(r'(\d+)', text)
                            if match:
                                post_number = match.group(1)
                                break
                except:
                    continue
                if post_number:
                    break
        except Exception:
            pass
        
        return post_number
    
    def extract_author_info(self, post_container):
        """Extract author information"""
        author_name = None
        author_title = None
        author_profile_url = None
        
        try:
            # Author name strategies
            name_selectors = [
                '.update-components-actor__name span[aria-hidden="true"]',
                '.update-components-actor__name .visually-hidden',
                '.update-components-actor__name strong',
                '.update-components-actor__name a span:not(.visually-hidden)',
                '.feed-shared-actor__name span[aria-hidden="true"]',
                '.feed-shared-actor__name strong'
            ]
            
            for selector in name_selectors:
                try:
                    name_elements = post_container.locator(selector).all()
                    for name_element in name_elements:
                        if name_element.is_visible(timeout=500):
                            text = self.clean_text(name_element.inner_text())
                            if (text and len(text) > 2 and 
                                'LinkedIn Member' not in text and
                                'visually-hidden' not in text.lower()):
                                author_name = text
                                break
                    if author_name:
                        break
                except:
                    continue
            
            # Profile URL and title extraction
            try:
                profile_selectors = ['.update-components-actor__name a', '.feed-shared-actor__name a']
                for selector in profile_selectors:
                    try:
                        link_element = post_container.locator(selector).first
                        if link_element.is_visible(timeout=1000):
                            href = link_element.get_attribute('href')
                            if href and '/in/' in href:
                                author_profile_url = href.split('?')[0]
                                break
                    except:
                        continue
            except:
                pass
            
            title_selectors = ['.update-components-actor__description', '.feed-shared-actor__description']
            for selector in title_selectors:
                try:
                    title_element = post_container.locator(selector).first
                    if title_element.is_visible(timeout=1000):
                        author_title = self.clean_text(title_element.inner_text())
                        break
                except:
                    continue
        
        except Exception as e:
            pass
        
        return author_name, author_title, author_profile_url
    
    def extract_post_content(self, post_container):
        """Extract post text content"""
        post_text = None
        
        content_selectors = [
            '.update-components-text .break-words',
            '.update-components-text',
            '.feed-shared-text .break-words',
            '.feed-shared-text'
        ]
        
        for selector in content_selectors:
            try:
                content_element = post_container.locator(selector).first
                if content_element.is_visible(timeout=1000):
                    post_text = self.clean_text(content_element.inner_text())
                    if post_text and len(post_text) > 10:
                        break
            except:
                continue
        
        return post_text
    
    def extract_post_date(self, post_container):
        """Enhanced post date extraction with better text parsing"""
        post_date = None
        post_date_raw = None
        
        try:
            date_selectors = [
                '.update-components-actor__sub-description time',
                '.feed-shared-actor__sub-description time', 
                'time[datetime]',
                '.update-components-actor__sub-description',
                '.feed-shared-actor__sub-description'
            ]
            
            for selector in date_selectors:
                try:
                    date_elements = post_container.locator(selector).all()
                    
                    for date_element in date_elements:
                        if date_element.is_visible(timeout=500):
                            # Get datetime attribute
                            datetime_attr = date_element.get_attribute('datetime')
                            if datetime_attr:
                                post_date = datetime_attr
                            
                            # Get raw text - this is the key improvement
                            date_text = self.clean_text(date_element.inner_text())
                            if date_text and len(date_text) > 2:
                                post_date_raw = date_text
                                if not post_date:
                                    post_date = date_text
                                break
                    
                    if post_date_raw:
                        break
                except Exception as e:
                    continue
                    
        except Exception as e:
            self.add_status(f"    ⚠️ Error extracting date: {e}")
        
        return post_date, post_date_raw
    
    def extract_engagement_metrics(self, post_container):
        """Extract engagement metrics"""
        likes_count = comments_count = reposts_count = None
        
        try:
            buttons = post_container.locator('button[aria-label*="reactions"], button[aria-label*="comment"], button[aria-label*="repost"]').all()
            
            for button in buttons:
                try:
                    aria_label = button.get_attribute('aria-label') or ''
                    button_text = button.inner_text()
                    
                    if 'reaction' in aria_label.lower() or 'like' in aria_label.lower():
                        match = re.search(r'(\d+)', button_text)
                        if match:
                            likes_count = match.group(1)
                    elif 'comment' in aria_label.lower():
                        match = re.search(r'(\d+)', button_text)
                        if match:
                            comments_count = match.group(1)
                    elif 'repost' in aria_label.lower():
                        match = re.search(r'(\d+)', button_text)
                        if match:
                            reposts_count = match.group(1)
                except:
                    continue
        except:
            pass
        
        return likes_count, comments_count, reposts_count
    
    def detect_post_type_and_media(self, post_container):
        """Detect post type and media"""
        post_type = "text"
        has_image = has_video = False
        
        try:
            if post_container.locator('img[src*="media"]').count() > 0:
                has_image = True
                post_type = "image"
            
            if post_container.locator('video').count() > 0:
                has_video = True
                post_type = "video"
            
            if post_container.locator('.update-components-article').count() > 0:
                post_type = "article"
        except:
            pass
        
        return post_type, has_image, has_video
    
    def scrape_single_post(self, post_container, username):
        """Scrape a single post and check if it's in date range"""
        try:
            # Extract all post data
            feed_post_number = self.extract_feed_post_number(post_container)
            author_name, author_title, author_profile_url = self.extract_author_info(post_container)
            post_text = self.extract_post_content(post_container)
            post_date, post_date_raw = self.extract_post_date(post_container)
            
            self.add_status(f"  🔍 Processing post with raw date: '{post_date_raw}'")
            
            # Generate hash for duplicate detection
            post_hash = self.generate_post_hash(author_name, post_text, post_date, feed_post_number, username)
            
            if post_hash in self.post_hashes_seen:
                return None
            
            self.post_hashes_seen.add(post_hash)
            
            # Convert LinkedIn time to actual date - using enhanced method
            estimated_date = self.date_range_manager.linkedin_time_to_date(post_date_raw)
            
            # Track this post date for stopping logic
            if estimated_date:
                self.recent_post_dates.append(estimated_date)
                # Keep only last 10 post dates
                if len(self.recent_post_dates) > 10:
                    self.recent_post_dates = self.recent_post_dates[-10:]
            
            # Check if post is in date range
            in_range = False
            if estimated_date and self.start_date and self.end_date:
                in_range = self.date_range_manager.is_date_in_range(estimated_date, self.start_date, self.end_date)
            
            # Extract additional data
            likes_count, comments_count, reposts_count = self.extract_engagement_metrics(post_container)
            post_type, has_image, has_video = self.detect_post_type_and_media(post_container)
            
            # Create post object
            post = LinkedInPost(
                post_id=post_hash[:10],
                author_name=author_name,
                author_username=username,
                author_title=author_title,
                author_profile_url=author_profile_url,
                post_text=post_text,
                post_date=post_date,
                post_date_raw=post_date_raw,
                estimated_post_date=estimated_date.isoformat() if estimated_date else None,
                post_url=self.page.url,
                likes_count=likes_count,
                comments_count=comments_count,
                reposts_count=reposts_count,
                post_type=post_type,
                has_image=has_image,
                has_video=has_video,
                feed_post_number=feed_post_number,
                in_date_range=in_range,
                scraped_at=datetime.now().isoformat()
            )
            
            return post
            
        except Exception as e:
            self.add_status(f"⚠️ Error scraping post: {e}")
            return None
    
    def scrape_user_posts_by_date_range(self, username):
        """Scrape ALL posts within the specified date range for a user"""
        user_in_range_posts = []
        user_total_posts_seen = 0
        scrolls_performed = 0
        consecutive_no_new_posts = 0
        
        try:
            self.add_status(f"\n🎯 Scraping posts for: {username}")
            if self.start_date and self.end_date:
                self.add_status(f"📅 Date range: {self.start_date} to {self.end_date}")
                self.add_status("🔍 Will scroll until we pass the date range...")
            else:
                self.add_status("📅 No date range set - collecting recent posts")
            
            # Reset recent post dates for this user
            self.recent_post_dates = []
            
            # Navigate to user's activity page
            activity_url = f"https://www.linkedin.com/in/{username}/recent-activity/all/"
            self.page.goto(activity_url, timeout=30000)
            time.sleep(5)
            
            if "recent-activity" not in self.page.url:
                self.add_status(f"❌ Could not access activity page for {username}")
                return 0
            
            self.add_status("🔄 Starting date-range-based collection...")
            
            # Continue scrolling until we've passed our date range
            while scrolls_performed < 50:
                
                try:
                    # Get visible posts
                    post_containers = self.page.locator('.feed-shared-update-v2').all()
                    valid_containers = [c for c in post_containers if c.locator('.update-components-text').count() > 0]
                    
                    posts_processed_this_round = 0
                    posts_in_range_this_round = 0
                    posts_outside_range_this_round = 0
                    
                    for container in valid_containers:
                        if container.is_visible():
                            post_data = self.scrape_single_post(container, username)
                            if post_data:
                                user_total_posts_seen += 1
                                posts_processed_this_round += 1
                                
                                if post_data.in_date_range:
                                    # Post is in our target range
                                    user_in_range_posts.append(post_data)
                                    self.all_scraped_posts.append(post_data)
                                    posts_in_range_this_round += 1
                                    self.posts_scraped_total += 1
                                    
                                    self.add_status(f"  ✅ IN RANGE: {post_data.post_date_raw or 'Unknown'} -> {post_data.estimated_post_date or 'Unknown date'}")
                                    content_preview = (post_data.post_text[:50] + "...") if post_data.post_text else "No text"
                                    self.add_status(f"     {content_preview}")
                                else:
                                    # Post is outside our range
                                    posts_outside_range_this_round += 1
                                    self.add_status(f"  📅 Outside range: {post_data.post_date_raw or 'Unknown'} -> {post_data.estimated_post_date or 'Unknown date'}")
                    
                    self.add_status(f"  📊 Round {scrolls_performed + 1}: {posts_processed_this_round} processed | {posts_in_range_this_round} in range | {posts_outside_range_this_round} outside")
                    
                    # Check if we should stop scrolling
                    if (self.start_date and self.end_date and 
                        self.date_range_manager.should_stop_scrolling(self.recent_post_dates, self.start_date, self.end_date)):
                        break
                    
                    # If no new posts were processed, increment counter
                    if posts_processed_this_round == 0:
                        consecutive_no_new_posts += 1
                        self.add_status(f"  ⚠️ No new posts in this round (streak: {consecutive_no_new_posts})")
                        
                        # If no new posts for several rounds, stop
                        if consecutive_no_new_posts >= 5:
                            self.add_status(f"  🛑 No new posts for {consecutive_no_new_posts} rounds - stopping")
                            break
                    else:
                        consecutive_no_new_posts = 0
                    
                    # Scroll to load more content
                    self.add_status(f"  📜 Scrolling to load more posts...")
                    self.page.evaluate('window.scrollBy(0, 1000)')
                    time.sleep(4)
                    scrolls_performed += 1
                    
                    # Check if we're at the bottom
                    at_bottom = self.page.evaluate('''
                        (window.innerHeight + window.pageYOffset) >= (document.body.offsetHeight - 300)
                    ''')
                    
                    if at_bottom:
                        self.add_status(f"  🎯 Reached bottom of page")
                        break
                        
                except Exception as e:
                    self.add_status(f"  ⚠️ Error processing posts: {e}")
                    break
            
            self.add_status(f"  📊 {username} SUMMARY:")
            self.add_status(f"     Total posts seen: {user_total_posts_seen}")
            self.add_status(f"     Posts in date range: {len(user_in_range_posts)}")
            self.add_status(f"     Scrolls performed: {scrolls_performed}")
            
            return len(user_in_range_posts)
            
        except Exception as e:
            self.add_status(f"❌ Error accessing {username}'s profile: {e}")
            return 0
    
    def save_results(self, filename_base=None):
        """Save all scraped posts to files"""
        if not self.all_scraped_posts:
            self.add_status("❌ No posts to save")
            return False
        
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        base_name = filename_base or f"fixed_date_range_posts_{timestamp}"
        
        try:
            # Save CSV
            csv_file = f"{base_name}.csv"
            with open(csv_file, 'w', newline='', encoding='utf-8') as csvfile:
                fieldnames = asdict(self.all_scraped_posts[0]).keys()
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                writer.writeheader()
                for post in self.all_scraped_posts:
                    writer.writerow(asdict(post))
            
            # Save JSON
            json_file = f"{base_name}.json"
            posts_data = [asdict(post) for post in self.all_scraped_posts]
            with open(json_file, 'w', encoding='utf-8') as jsonfile:
                json.dump(posts_data, jsonfile, indent=2, ensure_ascii=False)
            
            self.add_status(f"\n💾 RESULTS SAVED:")
            self.add_status(f"  📄 CSV: {csv_file}")
            self.add_status(f"  📄 JSON: {json_file}")
            self.add_status(f"  📊 Total posts in range: {len(self.all_scraped_posts)}")
            
            return True
            
        except Exception as e:
            self.add_status(f"❌ Error saving results: {e}")
            return False

# Global variables to track scraping status
scraping_active = False
scraping_thread = None
scraper_instance = None
results = []

def run_scraper(users, start_date, end_date):
    global scraping_active, scraper_instance, results
    
    scraping_active = True
    results = []
    
    cookie_manager = LinkedInCookieManager()
    user_manager = LinkedInUserManager()
    date_range_manager = EnhancedDateRangeManager()
    user_agent_string = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            slow_mo=200,
            args=['--disable-blink-features=AutomationControlled']
        )
        
        context = browser.new_context(
            user_agent=user_agent_string,
            viewport={"width": 1920, "height": 1080}
        )
        
        page = context.new_page()
        
        try:
            # Initialize scraper
            scraper_instance = FixedDateRangeLinkedInScraper(page, date_range_manager)
            if start_date and end_date:
                scraper_instance.set_date_range(start_date, end_date)
            
            # Handle login
            if cookie_manager.load_cookies(context) and cookie_manager.is_session_valid(page):
                scraper_instance.add_status("✅ Session valid!")
            else:
                scraper_instance.add_status("🔐 Login required...")
                page.goto("https://www.linkedin.com/login", timeout=60000)
                page.wait_for_selector("#username", timeout=30000)
                
                email = os.getenv("LINKEDIN_EMAIL") 
                password = os.getenv("LINKEDIN_PASSWORD")
                
                if email and password:
                    # Clear any existing text and type slowly
                    page.fill("#username", "")  # Clear first
                    page.type("#username", email, delay=150)  # 150ms delay between keystrokes
                    
                    page.fill("#password", "")  # Clear first  
                    page.type("#password", password, delay=120)  # 120ms delay between keystrokes
                    
                    # Add a small delay before clicking submit
                    time.sleep(random.uniform(2, 5))  # Random delay between 2-5 seconds
                    page.click('button[type="submit"]')
                    time.sleep(random.uniform(2, 5))  # Random delay between 2-5 seconds

                    
                    if any(x in page.url.lower() for x in ['challenge', 'captcha']):
                        scraper_instance.add_status("⚠️ Security check required - please complete manually")
                
                cookie_manager.save_cookies(context, user_agent_string)
            
            # Scrape each user
            successful_users = 0
            for i, username in enumerate(users, 1):
                if not scraping_active:
                    scraper_instance.add_status("⚠️ Scraping stopped by user")
                    break
                    
                scraper_instance.add_status(f"\n{'='*60}")
                scraper_instance.add_status(f"👤 USER {i}/{len(users)}: {username}")
                scraper_instance.add_status(f"{'='*60}")
                
                try:
                    posts_found = scraper_instance.scrape_user_posts_by_date_range(username)
                    if posts_found > 0:
                        successful_users += 1
                        scraper_instance.add_status(f"✅ {username}: {posts_found} posts found in date range")
                    else:
                        scraper_instance.add_status(f"❌ {username}: No posts found in specified date range")
                        
                    time.sleep(random.uniform(2, 5))  # Random delay between 2-5 seconds
                    
                except Exception as e:
                    scraper_instance.add_status(f"❌ Error scraping {username}: {e}")
            
            # Results summary
            total_posts = len(scraper_instance.all_scraped_posts)
            
            scraper_instance.add_status(f"\n" + "="*70)
            scraper_instance.add_status(f"📊 FIXED DATE RANGE SCRAPING SUMMARY")
            scraper_instance.add_status(f"{'='*70}")
            scraper_instance.add_status(f"👥 Users processed: {len(users)}")
            scraper_instance.add_status(f"✅ Users with posts found: {successful_users}")
            scraper_instance.add_status(f"📊 Total posts in range: {total_posts}")
            
            if start_date and end_date:
                scraper_instance.add_status(f"📅 Date range: {start_date} to {end_date}")
                scraper_instance.add_status("✨ Using fixed LinkedIn date parsing!")
            
            if total_posts > 0:
                # Save results
                if start_date and end_date:
                    date_str = f"{start_date.strftime('%d%m%Y')}_{end_date.strftime('%d%m%Y')}"
                else:
                    date_str = "recent"
                
                filename_base = f"fixed_linkedin_daterange_{len(users)}users_{date_str}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
                scraper_instance.save_results(filename_base)
                
                # Store results for display
                results = scraper_instance.all_scraped_posts[:10]  # Store first 10 for display
            else:
                scraper_instance.add_status("❌ No posts found in the specified date range")
                scraper_instance.add_status("💡 Check if the date parsing is working correctly")
            
            scraper_instance.add_status(f"\n🎉 Fixed date-range scraping completed!")
            
        except Exception as e:
            scraper_instance.add_status(f"❌ Error: {e}")
        finally:
            browser.close()
            scraping_active = False

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/scrape', methods=['POST'])
def scrape():
    global scraping_active, scraping_thread
    
    if scraping_active:
        flash('Scraping is already in progress!', 'warning')
        return redirect(url_for('index'))
    
    users_input = request.form.get('users', '')
    date_range = request.form.get('date_range', '')
    
    # Process users
    user_manager = LinkedInUserManager()
    users = []
    for user_input in users_input.strip().split('\n'):
        user_input = user_input.strip()
        if user_input:
            username = user_manager.extract_username(user_input)
            if username:
                users.append(username)
    
    if not users:
        flash('No valid LinkedIn usernames provided!', 'danger')
        return redirect(url_for('index'))
    
    # Process date range
    date_range_manager = EnhancedDateRangeManager()
    start_date, end_date = date_range_manager.parse_date_range(date_range)
    
    # Start scraping in a separate thread
    scraping_thread = threading.Thread(
        target=run_scraper,
        args=(users, start_date, end_date)
    )
    scraping_thread.start()
    
    flash('Scraping started! Check the status page for updates.', 'success')
    return redirect(url_for('status'))

@app.route('/status')
def status():
    return render_template('status.html', 
                          scraping_active=scraping_active, 
                          scraper=scraper_instance,
                          results=results)

@app.route('/api/status')
def api_status():
    if scraper_instance:
        return jsonify({
            'active': scraping_active,
            'messages': scraper_instance.status_messages,
            'results_count': len(scraper_instance.all_scraped_posts) if scraper_instance else 0
        })
    return jsonify({
        'active': scraping_active,
        'messages': [],
        'results_count': 0
    })

@app.route('/stop')
def stop_scraping():
    global scraping_active
    if scraping_active:
        scraping_active = False
        flash('Scraping stop requested. It will stop after the current operation completes.', 'info')
    else:
        flash('No active scraping process to stop.', 'info')
    return redirect(url_for('status'))

@app.route('/cookies')
def cookies():
    return render_template('cookies.html')

@app.route('/api/cookies/list')
def api_cookies_list():
    return jsonify(CookieUtils.list_saved_sessions())

@app.route('/api/cookies/check')
def api_cookies_check():
    return jsonify(CookieUtils.check_session_expiry())

@app.route('/api/cookies/clear', methods=['POST'])
def api_cookies_clear():
    return jsonify(CookieUtils.clear_all_sessions())

if __name__ == '__main__':
    app.run(debug=True)