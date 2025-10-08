from bs4 import BeautifulSoup
import json
import re

def clean(content):
    """Clean text by stripping and normalizing whitespace."""
    if not content:
        return "Not available"
    if not isinstance(content, str):
        content = str(content.get_text(separator=" ", strip=True)) if hasattr(content, "get_text") else str(content)
    text = re.sub(r"\s+", " ", content.strip())
    # Remove LinkedIn UI junk
    junk_phrases = [
        "Skip to main content", "Skip to search", "Keyboard shortcuts", "Close jump menu",
        "About this profile", "Activity", "Resources", "Add profile section"
    ]
    for phrase in junk_phrases:
        text = text.replace(phrase, "")
    return text.strip() if text.strip() else "Not available"


def extract_basic_info(soup):
    name = clean(soup.select_one("h1, .pv-text-details__left-panel h1"))
    headline = clean(soup.select_one(".text-body-medium, .pv-text-details__left-panel div"))
    location = clean(soup.select_one(".text-body-small.inline, .pv-top-card--list-panel li"))
    return name, headline, location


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

    # 2️⃣ Try sections with "About" in their title or heading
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


def parse_date_range(text):
    """Parse date range from text like 'Jan 2023 - Present' or 'Oct 2025 - Present · 1 mo'"""
    date_from = "Not available"
    date_to = "Not available"
    is_current = False
    
    # Look for full date patterns like "Oct 2025 - Present" or "Jan 2023 - Dec 2024"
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
        # Alternative pattern: "2023 - 2024" or "2023 - Present"
        year_pattern = r'(\d{4})\s*[-–]\s*(\d{4}|Present)'
        year_match = re.search(year_pattern, text, re.IGNORECASE)
        if year_match:
            date_from = year_match.group(1)
            date_to = year_match.group(2)
            if "present" in date_to.lower():
                is_current = True
    
    return date_from, date_to, is_current


def clean_details(text, role, company, location, date_from, date_to):
    """Remove redundant repetitions from details text"""
    details = text
    
    # Remove duplicate role at the beginning
    if role != "Not available":
        # Pattern: "Role Role Company..." -> "Role Company..."
        details = re.sub(rf'^{re.escape(role)}\s+{re.escape(role)}\s+', f'{role} ', details)
    
    # Remove duplicate company mentions
    if company != "Not available":
        # Pattern: "Company · Type ... Company · Type" -> "Company · Type ..."
        details = re.sub(rf'{re.escape(company)}(\s+·[^·]+?){re.escape(company)}', company + r'\1', details)
    
    # Remove duplicate date ranges
    if date_from != "Not available" and date_to != "Not available":
        date_pattern = rf'{re.escape(date_from)}\s*[-–]\s*{re.escape(date_to)}\s*·[^·]*{re.escape(date_from)}\s+to\s+{re.escape(date_to)}\s*·[^·]*'
        details = re.sub(date_pattern, f'{date_from} - {date_to} · ', details)
    
    # Remove duplicate location mentions
    if location != "Not available":
        # Clean location string for regex (remove extra info)
        base_location = re.split(r'\s+·', location)[0].strip()
        if base_location:
            # Pattern: "Location · Type Location · Type" -> "Location · Type"
            loc_pattern = rf'{re.escape(base_location)}[^\.]*?{re.escape(base_location)}'
            if re.search(loc_pattern, details):
                details = re.sub(loc_pattern, base_location, details, count=1)
    
    # Remove employment type repetitions (Full-time, Part-time, etc.)
    details = re.sub(r'(Full-time|Part-time|Internship|Contract)\s+·[^·]*?\1', r'\1', details, flags=re.IGNORECASE)
    
    # Clean up multiple spaces and separators
    details = re.sub(r'\s+', ' ', details)
    details = re.sub(r'·\s+·', '·', details)
    
    # Limit to 500 characters
    return details.strip()[:500]


def is_valid_job_entry(text, role):
    """Check if this is actually a job entry and not skills/other content"""
    # Filter out skills sections
    skills_indicators = [
        "skills", "+2 skills", "+3 skills", "+4 skills", "+5 skills",
        "and more", "show all", "see more"
    ]
    text_lower = text.lower()
    
    for indicator in skills_indicators:
        if indicator in text_lower and len(text) < 150:
            return False
    
    # Must have a date or be substantial content
    has_date = re.search(r'\d{4}', text) or "present" in text_lower
    is_substantial = len(text) > 100
    
    # Role shouldn't be just skills listing
    if role != "Not available" and any(indicator in role.lower() for indicator in skills_indicators):
        return False
    
    return has_date or is_substantial


def extract_experience(soup):
    """Enhanced experience extraction - extracts individual job entries"""
    experiences = []
    seen = set()

    # Find Experience section
    exp_heading = soup.find(lambda tag: tag.name in ["h2", "h3", "div"] and 
                           "experience" in tag.get_text(strip=True).lower() and
                           len(tag.get_text(strip=True)) < 50)
    
    if exp_heading:
        exp_section = exp_heading.find_parent(["section", "div"])
        if exp_section and len(exp_section.get_text(strip=True)) < 100:
            exp_section = exp_section.find_parent(["section", "div"])
    else:
        exp_section = soup.find("section", {"id": lambda x: x and "experience" in x.lower()})

    if not exp_section:
        return [{"company_name": "Not available", "role": "Not available", "date_from": "Not available", 
                 "date_to": "Not available", "details": "Not available", "is_current": False, 
                 "company_location": "Not available"}]

    # Find the main UL list (first level only)
    main_ul = exp_section.find("ul")
    if not main_ul:
        return [{"company_name": "Not available", "role": "Not available", "date_from": "Not available", 
                 "date_to": "Not available", "details": "Not available", "is_current": False, 
                 "company_location": "Not available"}]
    
    # Get only direct children li elements (not nested ones)
    job_items = main_ul.find_all("li", recursive=False)

    for job in job_items:
        full_text = job.get_text(separator=" ", strip=True)
        
        # Skip very short entries
        if len(full_text) < 50:
            continue
        
        # Extract role - look for first significant span
        role = "Not available"
        aria_spans = job.find_all("span", attrs={"aria-hidden": "true"})
        
        if aria_spans:
            # First span is usually the role
            role_text = clean(aria_spans[0].get_text(strip=True))
            if 3 < len(role_text) < 150:
                role = role_text

        # Validate this is a real job entry
        if not is_valid_job_entry(full_text, role):
            continue

        # Extract company name (usually second span, before the separator)
        company = "Not available"
        if len(aria_spans) > 1:
            company_text = clean(aria_spans[1].get_text(strip=True))
            # Clean up: remove employment type markers
            company_text = re.split(r'[·•]', company_text)[0].strip()
            # Remove trailing separator words
            company_text = re.sub(r'\s+(Internship|Full-time|Part-time|Contract|Freelance)$', '', company_text, flags=re.IGNORECASE)
            if len(company_text) > 2:
                company = company_text

        # Extract location
        location = "Not available"
        location_patterns = [
            r'([\w\s]+,\s*[\w\s]+,\s*Malaysia)',
            r'(Federal Territory of Kuala Lumpur, Malaysia)',
            r'(Remote|On-site|Hybrid)[^·]*'
        ]
        for pattern in location_patterns:
            loc_match = re.search(pattern, full_text)
            if loc_match:
                location = loc_match.group(1).strip()
                # Clean up location
                location = re.sub(r'\s*·.*$', '', location)
                break

        # Extract dates
        date_from, date_to, is_current = parse_date_range(full_text)

        # Clean details - remove redundant repetitions
        details = full_text
        # Remove duplicate role/company at start
        details = re.sub(rf'^{re.escape(role)}\s+{re.escape(role)}\s+', f'{role} ', details)
        details = re.sub(rf'{re.escape(company)}\s+[·•].*?{re.escape(company)}\s+[·•]', f'{company} · ', details)
        # Limit length
        details = details[:500]

        # Check for duplicates
        identifier = (role, company, date_from)
        if identifier in seen or role == "Not available":
            continue
        seen.add(identifier)

        experiences.append({
            "company_name": company,
            "company_location": location,
            "role": role,
            "date_from": date_from,
            "date_to": date_to,
            "details": details,
            "is_current": is_current
        })

    if not experiences:
        return [{"company_name": "Not available", "role": "Not available", "date_from": "Not available", 
                 "date_to": "Not available", "details": "Not available", "is_current": False, 
                 "company_location": "Not available"}]

    return experiences


def extract_education(soup):
    """Enhanced education extraction"""
    educations = []
    seen = set()

    # Find Education section
    edu_heading = soup.find(lambda tag: tag.name in ["h2", "h3", "div"] and 
                           "education" in tag.get_text(strip=True).lower() and
                           len(tag.get_text(strip=True)) < 50)
    
    if edu_heading:
        edu_section = edu_heading.find_parent(["section", "div"])
        if edu_section and len(edu_section.get_text(strip=True)) < 100:
            edu_section = edu_section.find_parent(["section", "div"])
    else:
        edu_section = soup.find("section", {"id": lambda x: x and "education" in x.lower()})

    if not edu_section:
        return [{"institution_name": "Not available", "degree": "Not available", "date_from": "Not available", 
                 "date_to": "Not available", "details": "Not available", "is_current": False, 
                 "institution_location": "Not available"}]

    # Find the main UL list
    main_ul = edu_section.find("ul")
    if not main_ul:
        return [{"institution_name": "Not available", "degree": "Not available", "date_from": "Not available", 
                 "date_to": "Not available", "details": "Not available", "is_current": False, 
                 "institution_location": "Not available"}]
    
    # Get only direct children li elements
    edu_items = main_ul.find_all("li", recursive=False)

    for edu in edu_items:
        full_text = edu.get_text(separator=" ", strip=True)
        
        if len(full_text) < 50:
            continue

        # Extract institution name
        institution = "Not available"
        aria_spans = edu.find_all("span", attrs={"aria-hidden": "true"})
        
        if aria_spans:
            inst_text = clean(aria_spans[0].get_text(strip=True))
            # Filter out degree names and detail text
            filter_keywords = ['Bachelor', 'Master', 'PhD', 'Diploma', 'Relevant Coursework', 
                             'Key Achievement', 'CGPA', 'Grade']
            if not any(keyword in inst_text for keyword in filter_keywords) and len(inst_text) > 3:
                institution = inst_text

        # Skip if this looks like coursework/achievement detail
        if any(keyword in full_text[:100] for keyword in ['Relevant Coursework', 'Key Achievement', 'Grade:']):
            if institution == "Not available":
                continue

        # Extract degree
        degree = "Not available"
        degree_keywords = ['Bachelor', 'Master', 'PhD', 'Diploma', 'Certificate', 'Associate', 'BSc', 'MSc', 'BA', 'MA']
        
        # Look through spans for degree
        for span in aria_spans[1:3] if len(aria_spans) > 1 else []:
            span_text = clean(span.get_text(strip=True))
            if any(keyword.lower() in span_text.lower() for keyword in degree_keywords):
                degree = span_text
                break
        
        # Fallback: search in full text
        if degree == "Not available":
            for keyword in degree_keywords:
                degree_match = re.search(rf'{keyword}[^·\n,]+', full_text, re.IGNORECASE)
                if degree_match:
                    degree = degree_match.group(0).strip()[:100]
                    break

        # Extract location
        location = "Not available"
        location_patterns = [
            r'Malaysia',
            r'Kuala Lumpur',
            r'United States',
            r'United Kingdom',
            r'Singapore'
        ]
        for pattern in location_patterns:
            if re.search(pattern, full_text):
                location = pattern
                break

        # Extract dates
        date_from, date_to, is_current = parse_date_range(full_text)
        
        # Clean details
        details = full_text
        # Remove duplicate institution/degree
        if institution != "Not available":
            details = details.replace(f"{institution} {institution}", institution, 1)
        if degree != "Not available":
            details = details.replace(f"{degree} {degree}", degree, 1)
        details = details[:500]

        # Check duplicates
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
            "institution_location": location
        })

    if not educations:
        return [{"institution_name": "Not available", "degree": "Not available", "date_from": "Not available", 
                 "date_to": "Not available", "details": "Not available", "is_current": False, 
                 "institution_location": "Not available"}]

    return educations


def extract_profile(file_path):
    with open(file_path, "r", encoding="utf-8") as f:
        html = f.read()

    soup = BeautifulSoup(html, "html.parser")

    name, headline, location = extract_basic_info(soup)
    about = extract_about(soup)
    experience = extract_experience(soup)
    education = extract_education(soup)

    data = {
        "name": name,
        "headline": headline,
        "location": location,
        "about": about,
        "experience": experience,
        "education": education
    }

    with open("linkedin_extracted.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print("\n✅ Extraction complete — saved to: linkedin_extracted.json")
    print(json.dumps(data, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    extract_profile("LinkedIn.html")