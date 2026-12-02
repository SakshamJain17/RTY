"""Bounded, read-only public-web tools with DNS pinning and redirect validation."""
import http.client
import io
import ipaddress
import re
import socket
import ssl
import urllib.parse
import urllib.robotparser
import xml.etree.ElementTree as ET

from bs4 import BeautifulSoup
from pypdf import PdfReader

USER_AGENT = 'AAJTAKResearchPrototype/0.1 (local editorial research; no affiliation)'
MAX_BYTES = 2_000_000


def public_target(url):
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname or parts.username or parts.password:
        raise ValueError('Only credential-free public http(s) URLs are allowed')
    port = parts.port or (443 if parts.scheme == 'https' else 80)
    if port not in (80, 443):
        raise ValueError('Only public web ports 80 and 443 are allowed')
    addresses = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    ips = list(dict.fromkeys(item[4][0] for item in addresses))
    if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
        raise ValueError('Private, loopback, link-local and reserved network targets are blocked')
    return parts, port, ips[0]


class PinnedHTTP(http.client.HTTPConnection):
    def __init__(self, host, port, ip, secure, timeout):
        super().__init__(host, port, timeout=timeout)
        self.ip = ip
        self.secure = secure

    def connect(self):
        self.sock = socket.create_connection((self.ip, self.port), self.timeout)
        if self.secure:
            self.sock = ssl.create_default_context().wrap_socket(self.sock, server_hostname=self.host)


def public_get(url, timeout=12, redirects=4):
    for _ in range(redirects + 1):
        parts, port, ip = public_target(url)
        conn = PinnedHTTP(parts.hostname, port, ip, parts.scheme == 'https', timeout)
        path = urllib.parse.urlunsplit(('', '', parts.path or '/', parts.query, ''))
        try:
            conn.request('GET', path, headers={'User-Agent': USER_AGENT, 'Accept-Encoding': 'identity'})
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader('Location')
                if not location:
                    raise ValueError('Redirect without Location')
                url = urllib.parse.urljoin(url, location)
                continue
            if response.status >= 400:
                raise ValueError(f'Upstream HTTP {response.status}')
            length = response.getheader('Content-Length')
            if length and int(length) > MAX_BYTES:
                raise ValueError('Source exceeds 2 MB limit')
            data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError('Source exceeds 2 MB limit')
            return data, response.getheader('Content-Type', ''), url
        finally:
            conn.close()
    raise ValueError('Too many redirects')


def extract_document(data, content_type, url=''):
    if 'pdf' in content_type or data.startswith(b'%PDF'):
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError('Encrypted PDFs are unsupported')
        text = '\n\n'.join(f'[Page {i + 1}]\n{page.extract_text() or ""}'
                           for i, page in enumerate(reader.pages[:30]))
        title = (reader.metadata.title if reader.metadata else None) or 'Uploaded PDF'
    elif 'html' in content_type or b'<html' in data[:500].lower():
        soup = BeautifulSoup(data, 'html.parser')
        title = soup.title.get_text(' ', strip=True) if soup.title else url
        for node in soup(['script', 'style', 'nav', 'footer', 'header', 'noscript', 'form']):
            node.decompose()
        article = soup.find('article') or soup.find('main') or soup.body or soup
        text = article.get_text('\n', strip=True)
    elif any(t in content_type for t in ('text/', 'json', 'xml')):
        title, text = url or 'Text source', data.decode('utf-8', errors='replace')
    else:
        raise ValueError('Only HTML, text, RSS/XML and PDF sources are supported')
    text = re.sub(r'\n{3,}', '\n\n', text).strip()
    if len(text) < 30:
        raise ValueError('Source has too little extractable text; paywalls and JavaScript are not bypassed')
    return {'title': str(title)[:300], 'content': text[:60000]}


def fetch_document(url):
    # Respect an explicit robots disallow. Absence/failure is reported, not fabricated as permission.
    parts, _, _ = public_target(url)
    robots_status = 'unavailable'
    try:
        raw, _, _ = public_get(urllib.parse.urlunsplit((parts.scheme, parts.netloc, '/robots.txt', '', '')))
        parser = urllib.robotparser.RobotFileParser()
        parser.parse(raw.decode('utf-8', errors='replace').splitlines())
        if not parser.can_fetch(USER_AGENT, url):
            raise PermissionError('Publisher robots.txt disallows this fetch')
        robots_status = 'allowed'
    except PermissionError:
        raise
    except (ValueError, OSError, http.client.HTTPException):
        pass
    raw, kind, final_url = public_get(url)
    result = extract_document(raw, kind, final_url)
    result.update(url=final_url, publisher=urllib.parse.urlsplit(final_url).hostname,
                  robots_status=robots_status)
    return result


def read_feed(url):
    raw, _, _ = public_get(url)
    root = ET.fromstring(raw)
    items = []
    for entry in root.findall('.//item')[:12]:
        link = entry.findtext('link') or ''
        if not link.startswith(('https://', 'http://')):
            continue
        items.append({'title': entry.findtext('title') or 'Untitled', 'url': link,
                      'published_at': entry.findtext('pubDate'),
                      'snippet': BeautifulSoup(entry.findtext('description') or '', 'html.parser').get_text(' ', strip=True)[:800]})
    if not items:
        ns = {'a': 'http://www.w3.org/2005/Atom'}
        for entry in root.findall('a:entry', ns)[:12]:
            link = entry.find('a:link', ns)
            if link is not None and link.attrib.get('href', '').startswith(('https://', 'http://')):
                items.append({'title': entry.findtext('a:title', default='Untitled', namespaces=ns),
                              'url': link.attrib['href'],
                              'published_at': entry.findtext('a:updated', namespaces=ns), 'snippet': ''})
    return items


def search_news(query):
    """Free RSS discovery, not a full-web search API. Snippets are not evidence."""
    return read_feed('https://news.google.com/rss/search?' + urllib.parse.urlencode(
        {'q': query, 'hl': 'en-IN', 'gl': 'IN', 'ceid': 'IN:en'}))[:8]
