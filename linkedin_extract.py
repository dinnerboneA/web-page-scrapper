from bs4 import BeautifulSoup
import json
import re
import difflib
from datetime import datetime  

# ---------------------------------------------------------------------------
# Utilities
# ---------------------------------------------------------------------------
def clean(content):
    """Clean text by stripping and normalizing whitespace."""
    if not content:
        return "Not available"
    if not isinstance(content, str):
        content = str(content.get_text(separator=" ", strip=True)) if hasattr(content, "get_text") else str(content)
    text = re.sub(r'\s+', ' ', content.strip())
    # Remove LinkedIn UI junk
    junk_phrases = [
        "Skip to main content", "Skip to search", "Keyboard shortcuts", "Close jump menu",
        "About this profile", "Activity", "Resources", "Add profile section", "See more"
    ]
    for phrase in junk_phrases:
        text = text.replace(phrase, "")
    return text.strip() if text.strip() else "Not available"

# ---------------------------------------------------------------------------
# Basic info
# ---------------------------------------------------------------------------
def extract_basic_info(soup):
    name = clean(soup.select_one("h1, .pv-text-details__left-panel h1"))
    headline = clean(soup.select_one(".text-body-medium, .pv-text-details__left-panel div"))
    location = clean(soup.select_one(".text-body-small.inline, .pv-top-card--list-panel li"))
    return name, headline, location

# ---------------------------------------------------------------------------
# About extraction (keeps your original logic)
# ---------------------------------------------------------------------------
def extract_about(soup):
    """
    Detects About section text robustly — including hidden spans
    Works for any LinkedIn profile HTML saved via browser.
    """
    about_text = "Not available"

    # 1️⃣ Try the direct container (new LinkedIn class)
    divs = soup.find_all("div", class_=lambda c: c and "xDzZmSnrPKJAJzHARQIBeSJCnNzYYSyDjUvNQ" in c)
    for div in divs:
        spans = div.find_all("span")
        for span in spans:
            text = span.get_text(separator=" ", strip=True)
            if len(text) > 50:  # must be long enough to be real text
                return clean(text)

    # 2️⃣ Try sections with “About” in their title or heading
    possible_headings = soup.find_all(["h2", "div", "section"], string=re.compile("About", re.I))
    for heading in possible_headings:
        container = heading.find_next(["div", "section"])
        if container:
            text = container.get_text(separator=" ", strip=True)
            if len(text) > 50:
                return clean(text)

    # 3️⃣ Fallback: find longest span with reasonable length
    candidates = [
        clean(span.get_text(separator=" ", strip=True))
        for span in soup.find_all("span")
        if 100 < len(span.get_text(strip=True)) < 2000
    ]
    if candidates:
        about_text = max(candidates, key=len)

    return about_text if len(about_text) > 50 else "Not available"

# ---------------------------------------------------------------------------
# Date parsing helpers
# ---------------------------------------------------------------------------
def parse_date_range(text):
    """Parse date range from text like 'Jan 2023 - Present' or 'Oct 2025 - Present · 1 mo'"""
    date_from = "Not available"
    date_to = "Not available"
    is_current = False

    full_date_pattern = r'(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(\d{4})\s*[-–]\s*(Present|(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{4})'
    full_match = re.search(full_date_pattern, text, re.IGNORECASE)

    if full_match:
        date_from = f"{full_match.group(1)} {full_match.group(2)}"
        if "present" in full_match.group(3).lower():
            date_to = "Present"
            is_current = True
        else:
            date_to = full_match.group(3).strip()
    else:
        year_pattern = r'(\d{4})\s*[-–]\s*(\d{4}|Present)'
        year_match = re.search(year_pattern, text, re.IGNORECASE)
        if year_match:
            date_from = year_match.group(1)
            date_to = year_match.group(2)
            if "present" in date_to.lower():
                is_current = True

    # --- Check if the end date is in the future (mark as current) ---
    if not is_current and date_to != "Not available":
        try:
            # Try parsing formats like "Nov 2027"
            date_to_obj = datetime.strptime(date_to, "%b %Y")
            if date_to_obj > datetime.now():
                is_current = True
        except ValueError:
            # Fallback for formats like just "2027"
            try:
                date_to_obj = datetime.strptime(date_to, "%Y")
                if date_to_obj.year > datetime.now().year:
                    is_current = True
            except ValueError:
                pass  # Date format not recognized, can't compare

    return date_from, date_to, is_current

# ---------------------------------------------------------------------------
# Job validation helper
# ---------------------------------------------------------------------------
def is_valid_job_entry(text, role):
    """Check if this is actually a job entry and not skills/other content"""
    skills_indicators = ["skills", "+2 skills", "+3 skills", "+4 skills", "+5 skills", "and more", "show all", "see more"]
    text_lower = text.lower()

    for indicator in skills_indicators:
        if indicator in text_lower and len(text) < 150:
            return False

    has_date = re.search(r'\d{4}', text) or "present" in text_lower
    is_substantial = len(text) > 100

    if role != "Not available" and any(indicator in role.lower() for indicator in skills_indicators):
        return False

    return has_date or is_substantial

# ---------------------------------------------------------------------------
# Experience extraction
# ---------------------------------------------------------------------------
def extract_experience(soup):
    """Enhanced experience extraction - extracts individual job entries"""
    experiences = []
    seen = set()

    exp_heading = soup.find(lambda tag: tag.name in ["h2", "h3", "div"] and "experience" in tag.get_text(strip=True).lower() and len(tag.get_text(strip=True)) < 50)

    exp_section = None
    if exp_heading:
        exp_section = exp_heading.find_parent(["section", "div"])
    if not exp_section:
        exp_section = soup.find("section", id="experience")

    if not exp_section:
        return []

    main_ul = exp_section.find("ul")
    if not main_ul:
        return []

    # Use only the first-level li elements (top-level positions)
    job_items = main_ul.find_all("li", recursive=False)

    for job in job_items:
        full_text = job.get_text(separator=" ", strip=True)

        if len(full_text) < 50:
            continue

        role, company = "Not available", "Not available"
        aria_spans = job.find_all("span", attrs={"aria-hidden": "true"})

        if aria_spans:
            role_text = clean(aria_spans[0].get_text(strip=True))
            if 3 < len(role_text) < 150 and not any(kw in role_text for kw in ["·", "mos", "yrs"]):
                role = role_text

        if not is_valid_job_entry(full_text, role):
            continue

        if len(aria_spans) > 1:
            company_text = clean(aria_spans[1].get_text(strip=True))
            company_text = re.split(r'[·•]', company_text)[0].strip()
            if len(company_text) > 2:
                company = company_text

        # --- Separate Location and Job Type Extraction ---
        job_type = "Not available"
        job_type_match = re.search(r'On-site|Remote|Hybrid', full_text, re.IGNORECASE)
        if job_type_match:
            job_type = job_type_match.group(0)

        location = "Not available"
        # loosened location pattern -> catch "Federal Territory of Kuala Lumpur, Malaysia" and similar
        location_pattern = r'([A-Z][\w\s\-\.&]+,\s*[A-Z][\w\s\-\.&]+(?:,\s*[A-Za-z\s]+)?)'
        location_match = re.search(location_pattern, full_text)
        if location_match:
            loc_candidate = location_match.group(0).strip()
            # small sanity check: avoid matching role/company repeated text as location
            if len(loc_candidate) > 3 and not re.search(r'\b(engineer|intern|developer|software|talentscreen)\b', loc_candidate, re.I):
                location = loc_candidate

        date_from, date_to, is_current = parse_date_range(full_text)

        details_div = job.select_one("div[class*='inline-show-more-text']")
        details = clean(details_div.get_text(separator='\n', strip=True)) if details_div else "Not available"

        identifier = (role, company, date_from)
        if identifier in seen or role == "Not available":
            continue
        seen.add(identifier)

        experiences.append({
            "company_name": company,
            "company_location": location,
            "job_type": job_type,
            "role": role,
            "date_from": date_from,
            "date_to": date_to,
            "details": details,
            "is_current": is_current
        })

    return experiences

# ---------------------------------------------------------------------------
# Education extraction
# ---------------------------------------------------------------------------
def extract_education(soup):
    """Enhanced education extraction"""
    educations = []
    seen = set()

    edu_heading = soup.find(lambda tag: tag.name in ["h2", "h3", "div"] and "education" in tag.get_text(strip=True).lower() and len(tag.get_text(strip=True)) < 50)

    edu_section = None
    if edu_heading:
        edu_section = edu_heading.find_parent(["section", "div"])
    if not edu_section:
        edu_section = soup.find("section", id="education")

    if not edu_section:
        return []

    main_ul = edu_section.find("ul")
    if not main_ul:
        return []

    edu_items = main_ul.find_all("li", recursive=False)

    for edu in edu_items:
        full_text = edu.get_text(separator=" ", strip=True)
        if len(full_text) < 50:
            continue

        institution, degree = "Not available", "Not available"
        aria_spans = edu.find_all("span", attrs={"aria-hidden": "true"})

        if aria_spans:
            institution = clean(aria_spans[0].get_text(strip=True))

        if len(aria_spans) > 1:
            degree_text = clean(aria_spans[1].get_text(strip=True))
            if any(keyword in degree_text for keyword in ['Bachelor', 'Master', 'Diploma', 'degree', 'Intermediate']):
                degree = degree_text

        date_from, date_to, is_current = parse_date_range(full_text)

        details_divs = edu.select("div[class*='inline-show-more-text'] span[aria-hidden='true']")
        details_list = [clean(div.get_text(separator=' ', strip=True)) for div in details_divs]
        details = ' '.join(details_list) if details_list else "Not available"

        identifier = (institution, degree, date_from)
        if identifier in seen or institution == "Not available":
            continue
        seen.add(identifier)

        educations.append({
            "institution_name": institution,
            "degree": degree,
            "date_from": date_from,
            "date_to": date_to,
            "details": details,
            "is_current": is_current,
        })

    return educations

# ---------------------------------------------------------------------------
# About duplication detection (new)
# ---------------------------------------------------------------------------
SIMILARITY_THRESHOLD = 0.90

def is_about_duplicate(about, experiences, educations, threshold=SIMILARITY_THRESHOLD):
    """
    Return True if `about` is effectively the same as any experience.details
    or education.details (or other fields). Comparison:
      - normalize whitespace & lowercase
      - exact equality or substring containment
      - similarity ratio >= threshold
    """
    if not about or about == "Not available":
        return False

    def norm(s):
        return " ".join(str(s).lower().split())

    a = norm(about)

    def check_field(field_text):
        if not field_text or field_text == "Not available":
            return False
        f = norm(field_text)
        if not f:
            return False
        if a == f:                      # exact match
            return True
        if a in f or f in a:            # substring
            return True
        # similarity
        ratio = difflib.SequenceMatcher(None, a, f).ratio()
        if ratio >= threshold:
            return True
        return False

    # Check experiences
    for e in experiences or []:
        for key in ("details", "company_name", "role", "company_location"):
            if key in e and check_field(e.get(key)):
                return True

    # Check educations
    for ed in educations or []:
        for key in ("details", "degree", "institution_name", "institution_location"):
            if key in ed and check_field(ed.get(key)):
                return True

    return False

# ---------------------------------------------------------------------------
# Main extraction and orchestration
# ---------------------------------------------------------------------------
def extract_profile():
    # --- Define your paths here ---
    input_html_path = r"C:\Users\ahmed\OneDrive\Documents\Image-AI\laravel scrapper\html-processor-api\storage\app\private\scraped_pages\LinkedIn1.html"  # your HTML file
    extra_output_path = r"C:\Users\ahmed\OneDrive\Documents\Image-AI\laravel scrapper\html-processor-api\storage\app\private\data.json"  # extra JSON anywhere

    # --- Read the HTML file ---
    with open(input_html_path, "r", encoding="utf-8") as f:
        html = f.read()

    soup = BeautifulSoup(html, "html.parser")

    # --- Extract information ---
    name, headline, location = extract_basic_info(soup)
    about = extract_about(soup)
    experience = extract_experience(soup)
    education = extract_education(soup)

    # --- Fix: avoid about duplication ---
    if is_about_duplicate(about, experience, education, threshold=SIMILARITY_THRESHOLD):
        about = "Not available"

    # --- Create JSON object ---
    data = {
        "name": name,
        "headline": headline,
        "location": location,
        "about": about,
        "experience": experience,
        "education": education
    }

    # --- Default output file (same folder) ---
    with open("linkedin_extracted.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print("\n✅ Extraction complete — saved to: linkedin_extracted.json")

    # --- Extra output anywhere on device ---
    try:
        import os
        os.makedirs(os.path.dirname(extra_output_path), exist_ok=True)
        with open(extra_output_path, "w", encoding="utf-8") as f2:
            json.dump(data, f2, ensure_ascii=False, indent=2)
        print(f"📁 Extra copy saved to: {extra_output_path}")
    except Exception as e:
        print(f"⚠️ Could not save extra copy: {e}")

    # --- Print preview in terminal ---
    print(json.dumps(data, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    extract_profile()
