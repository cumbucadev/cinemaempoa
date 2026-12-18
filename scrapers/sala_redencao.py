import os
import re
import sys
from datetime import datetime, timedelta

import icalendar
import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from zoneinfo import ZoneInfo

from scrapers.http_cache import fetch_page
from utils import get_formatted_day_str, string_is_day

# (connect, read) seconds: without one, a host that stops answering hangs the
# whole scraping run.
REQUEST_TIMEOUT = (10, 30)


class SalaRedencao:
    def __init__(self, date: str | None = None):
        if date:
            self.date = date
        else:
            self.date = self._get_today_ymd()

        self.url = "https://www.ufrgs.br/difusaocultural/salaredencao/"
        self.news_url = "https://www.ufrgs.br/difusaocultural/noticias/"
        self.google_calendar_ical_url = "https://calendar.google.com/calendar/ical/calendariosalaredencao%40gmail.com/public/basic.ics"
        self.events = []

        self.dir = os.path.join("sala-redencao")
        os.makedirs(self.dir, exist_ok=True)

        self.scrape_dir = os.path.join(self.dir, self.date)
        os.makedirs(self.scrape_dir, exist_ok=True)

    def _get_today_ymd(self):
        cur_datetime = datetime.now()
        cur_date = cur_datetime.strftime("%Y-%m-%d")
        return cur_date

    def _get_todays_lp_url(self):
        return self.url

    def _get_lp_file(self):
        return os.path.join(self.scrape_dir, "landing.html")

    def _get_landing_page_html(self) -> str:
        return self._get_page_html(self._get_lp_file(), self.url)

    def _get_news_page_file(self):
        return os.path.join(self.scrape_dir, "news.html")

    def _get_news_page_html(self):
        return self._get_page_html(self._get_news_page_file(), self.news_url)

    def _get_page_html(self, file, url):
        """Returns contents from file, or GET from url and save to file"""
        return fetch_page(file, lambda: self._fetch(url))

    def _fetch(self, url) -> requests.Response:
        """GETs a UFRGS page, retrying with backoff: the site often drops
        connections mid-handshake."""
        retry = Retry(total=3, backoff_factor=1, status_forcelist=[502, 503, 504])
        with requests.Session() as session:
            session.mount("https://", HTTPAdapter(max_retries=retry))
            return session.get(url, timeout=REQUEST_TIMEOUT)

    def _get_events_blog_post_url(self):
        landing_page_soup = BeautifulSoup(self._get_news_page_html(), "html.parser")
        full_post_links = landing_page_soup.css.select(".entire-meta-link")
        for full_post_link in full_post_links:
            event_url = full_post_link["href"]
            if event_url and event_url not in self.events:
                self.events.append(event_url)
        return self.events

    def _parse_blog_post_with_regex(self, event_soup, event_url):
        event_content_inner = event_soup.css.select_one("div.content-inner")
        # pattern = r"([\w\s]+)\(dir\. ([\w\s]+) \| ([\w\s]+) \| (\d{4}) \| (\d+ min)\)(.*?)\d{1,2} de [a-z]+ \| [\w\-]+ \| \d{1,2}[hH]"
        pattern = r"([\w\s]+)\(dir\. ([\w\s]+) \| ([\w\s]+) \| (\d{4}) \| (\d+ min)\)(.*?)((?:\d{1,2} de [a-z]+ \| [\w\-]+ \| \d{1,2}[hH]\s*)+)"
        matches = re.findall(pattern, event_content_inner.text, re.DOTALL)
        feats = []
        for movie in matches:
            screening_dates = re.findall(
                r"(\d{1,2} de [a-z]+ \| [\w\-]+ \| \d{1,2}[hH])", movie[6]
            )
            time = []
            for date in screening_dates:
                if not string_is_day(date, self.date):
                    continue
                time.append(date)

            if len(time) == 0:
                # no screenings today!
                continue

            title = movie[0].strip()
            director = movie[1].strip()
            countries = movie[2].strip()
            year = movie[3]
            duration = movie[4].strip()
            excerpt = movie[5].strip()

            feature = {
                "poster": "",
                "time": "\n".join(time),
                "title": title,
                "original_title": "",
                "price": "",
                "director": director,
                "classification": "",
                "general_info": countries + " / " + year + " / " + duration,
                "excerpt": excerpt,
                "read_more": event_url,
            }

            feats.append(feature)
        return feats

    def _parse_blog_post_by_html(self, blog_post_soup, blog_post_url):
        """Looks for <p> tags with content in format

        <strong>MOVIE TILE</strong><br>
        (dir. director person | Country | 1950 | 123 min)<br>
        Short movie sinopsis.<br>
        <em>04 de setembro | segunda-feira | 16h</em><br>
        <em>06 de setembro | quarta-feira | 19h</em><br>
        <em>21 de setembro | quinta-feira | 16h</em><br><br>

        there might be multiple movies inside each <p> tag"""
        content_inner = blog_post_soup.find("div", class_="content-inner")
        p_tags = content_inner.find_all("p")
        feats = []
        pattern = r"([,\w\s]+)\([Dd]ir\. ([\w\s]+) \| ([\w\s]+) \| (\d{4}) \| (\d+ min)"
        for p_tag in p_tags:
            matches = re.findall(pattern, p_tag.text, re.DOTALL)
            for movie in matches:
                screening_dates = re.findall(
                    r"(\d{1,2} de [a-z]+ \| [\w\-]+ \| \d{1,2}[hH])", p_tag.text
                )
                if len(screening_dates) == 0:
                    continue

                # find the index of the first matching group from `movie`
                excerpt_start = p_tag.text.find(movie[4])
                # find the index of the first screening date
                excerpt_end = p_tag.text.find(screening_dates[0])

                # Consider the text between the `movie` and the `screening_dates`
                # as the excerpt. Include the `movie` in the excerpt to avoid complex parsing.
                excerpt = p_tag.text[excerpt_start:excerpt_end]
                excerpt = movie[4] + " " + excerpt
                excerpt = excerpt.strip()

                time = []
                for date in screening_dates:
                    if not string_is_day(date, self.date):
                        continue
                    time.append(date)

                if len(time) == 0:
                    # no screenings today!
                    continue

                title = movie[0].strip()
                director = movie[1].strip()
                countries = movie[2].strip()
                year = movie[3]
                duration = movie[4].strip()

                feature = {
                    "poster": "",
                    "time": "\n".join(time),
                    "title": title,
                    "original_title": "",
                    "price": "",
                    "director": director,
                    "classification": "",
                    "general_info": countries + " / " + year + " / " + duration,
                    "excerpt": excerpt,
                    "read_more": blog_post_url,
                }
                feats.append(feature)
        return feats

    def _get_next_sibling_with_content(self, tag):
        next_sibling = tag.next_sibling
        if next_sibling is None:
            # bail early if there are no more tags to parse
            return
        if next_sibling.text.strip() != "":
            return next_sibling
        return self._get_next_sibling_with_content(next_sibling)

    def _get_prev_sibling_with_content(self, tag):
        prev_sibling = tag.previous_sibling
        if prev_sibling is None:
            # bail early if there are no more tags to parse
            return
        if prev_sibling.text.strip() != "":
            return prev_sibling
        return self._get_prev_sibling_with_content(prev_sibling)

    def _parse_blog_post_alternate_format(self, blog_post_soup, blog_post_url):
        """Looks for movies in the following format

        <p><strong>13 de setembro</strong></p>
        <p><strong>MOVIE TITLE</strong></p>
        <p>(Country, 2022, 1h15min. Direção: director person. Distribuição: Something Something.)</p>
        <p><strong>Temas: </strong>Various. Dot. Separated. Words.</p>
        <p><strong>Sinopse: </strong> Short movie description.</p>

        Returns the first parsed match."""
        p_tags = blog_post_soup.find("div", class_="content-inner").find_all("p")
        current_day_str = get_formatted_day_str(self.date)
        for p_tag in p_tags:
            if not p_tag.text.startswith(current_day_str):
                continue
            # found a movie that screens today

            # next tag with content is the title
            title_tag = self._get_next_sibling_with_content(p_tag)
            if title_tag is None:
                continue
            title = title_tag.text

            # next tag should be movie release info in format
            # (Country, 2022, 1h15min. Direção: Director Person. Distribuição: Something Something.)
            release_info_tag = self._get_next_sibling_with_content(title_tag)
            release_info = release_info_tag.text.split(".")
            for idx, info_n in enumerate(release_info):
                info = info_n.strip()
                if idx == 0:
                    general_info = info.lstrip("(")
                    continue
                if not info.startswith("Direção: "):
                    continue
                director = info.replace("Direção: ", "")

            excerpt = None
            curr_tag = self._get_next_sibling_with_content(release_info_tag)
            while excerpt is None:
                curr_tag = self._get_next_sibling_with_content(curr_tag)
                if curr_tag.text.startswith("Sinopse"):
                    excerpt = curr_tag.text

            # backtrack over <p> tags in search for screening time
            time = ""
            prev_tag = self._get_prev_sibling_with_content(p_tag)
            while time == "" and prev_tag is not None:
                prev_tag = self._get_prev_sibling_with_content(prev_tag)
                if prev_tag is None:
                    break
                screening_time_match = re.match(
                    rf"^Dia {current_day_str},[\w\s-]+, às (\d{{2}}h(\d{{2}})?)",
                    prev_tag.text,
                )
                if screening_time_match:
                    time = screening_time_match[1]

            return {
                "poster": "",
                "time": time,
                "title": title,
                "original_title": "",
                "price": "",
                "director": director,
                "classification": "",
                "general_info": general_info,
                "excerpt": excerpt,
                "read_more": blog_post_url,
            }
        return None

    def _get_events_blog_post_html(self):
        events_html_dir = os.path.join(self.scrape_dir, "events")
        os.makedirs(events_html_dir, exist_ok=True)
        features = []
        for event_url in self.events:
            event_url_stripped = event_url.rstrip("/")
            event_slug = f"{event_url_stripped.split('/')[-1]}.html"
            event_file = os.path.join(events_html_dir, event_slug)
            event_html = self._get_page_html(event_file, event_url)

            event_soup = BeautifulSoup(event_html, "html.parser")
            blog_features = self._parse_blog_post_by_html(event_soup, event_url)

            if len(blog_features) == 0:
                # try another format
                feature = self._parse_blog_post_alternate_format(event_soup, event_url)
                if feature is not None:
                    blog_features.append(feature)

            if len(blog_features) == 0:
                # try to parse raw text content from the html
                blog_features = self._parse_blog_post_with_regex(event_soup, event_url)

            features = features + blog_features
        return features

    def _fetch_google_calendar(self) -> icalendar.Calendar:
        """Fetches and returns the Google Calendar as an icalendar.Calendar instance"""
        calendar_ics = requests.get(
            self.google_calendar_ical_url, timeout=REQUEST_TIMEOUT
        )
        calendar_ics.raise_for_status()
        gcal = icalendar.Calendar.from_ical(calendar_ics.content)
        return gcal

    def _clean_gcal_html(self, raw_html):
        """Cleans HTML tags from Google Calendar event description"""
        soup = BeautifulSoup(raw_html, "html.parser")
        return soup.get_text(separator="\n", strip=True)

    def _parse_google_calendar_events(self, gcal: icalendar.Calendar):
        """Parses events from the fetched Google Calendar"""
        feats = []
        description_pattern = r"\([Dd]ir\.\s*([^|]+)\s*\|\s*([^|]+)\s*\|\s*([^|]+)\s*\|\s*([^|]+)\s*\|\s*([^)]+)\)"
        date_range_start = datetime.strptime(self.date, "%Y-%m-%d").date()
        date_range_end = date_range_start + timedelta(days=30)

        for event in gcal.walk("vevent"):
            if not isinstance(event.start, datetime):
                continue

            if not (date_range_start <= event.start.date() <= date_range_end):
                continue

            description = event.get("description")

            if not description:
                continue

            description_text = self._clean_gcal_html(description)

            matches = re.findall(description_pattern, str(description_text), re.DOTALL)

            for movie in matches:
                screening_dates = re.findall(
                    r"(\d{1,2} de [a-z]+ \| [\w\-]+ \| \d{1,2}[hH])", description_text
                )

                # find the index of the first matching group from `movie`
                excerpt_start = description_text.find(movie[4]) + len(movie[4]) + 1

                # find the index of the first screening date
                excerpt_end = (
                    description_text.find(screening_dates[0])
                    if len(screening_dates) > 0
                    else None
                )

                # Consider the text between the `movie` and the `screening_dates`
                # as the excerpt. Include the `movie` in the excerpt to avoid complex parsing.
                excerpt = description_text[excerpt_start:excerpt_end]
                excerpt = excerpt.strip()

                time = [
                    event.start.astimezone(ZoneInfo("America/Sao_Paulo")).strftime(
                        "%Y-%m-%dT%H:%M"
                    )
                ]
                title = str(event.get("summary"))
                director = movie[0].strip()
                countries = movie[1].strip()
                year = movie[2]
                duration = movie[3].strip()
                # text after duration can display genre, classification and more, but without consistency, thus it will be stored as residual info for now
                residual_info = movie[4].strip()

                feature = {
                    "poster": "",
                    "time": time,
                    "title": title,
                    "original_title": "",
                    "price": "",
                    "director": director,
                    "classification": "",
                    "general_info": countries
                    + " / "
                    + year
                    + " / "
                    + duration
                    + " / "
                    + residual_info.replace("|", "/"),
                    "excerpt": excerpt,
                    # A calendar event has no source post: linking the
                    # .ics feed itself only downloads a file (#181).
                    # The import backfills this once the blog post
                    # for the same screening is found.
                    "read_more": "",
                }
                feats.append(feature)

        return feats

    def _get_blog_post_features(self):
        """Features from the UFRGS news posts, or [] when the site can't be
        reached - it resets the production server's connections, and that
        must not cost us the Google Calendar's features. The error still
        goes to stderr so the workflow log shows the source is down."""
        try:
            self._get_events_blog_post_url()
            return self._get_events_blog_post_html()
        except requests.exceptions.RequestException as e:
            print(
                f"Sala Redenção: site da UFRGS inacessível, usando só o "
                f"Google Calendar ({e})",
                file=sys.stderr,
            )
            return []

    def get_daily_features_json(self) -> str:
        features = self._get_blog_post_features()
        # try to fetch events from official Google Calendar from Sala Redenção
        gcal = self._fetch_google_calendar()
        gcal_features = self._parse_google_calendar_events(gcal)
        return features + gcal_features
