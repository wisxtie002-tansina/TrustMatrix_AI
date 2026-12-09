"""Offline URL security analysis for Phase 13 QR payloads.

Strictly offline: this module never fetches a URL, never resolves DNS and never contacts a reputation
service (it imports no networking module). Every indicator is a documented heuristic computed from the
URL text alone; each one states what it can and cannot show. A clean result is NOT a statement that a
site is safe, and some legitimate URLs will trigger indicators (false positives).

Checks: hidden/bidirectional characters, scheme (dangerous / app / plain HTTP), user-info ("@") tricks,
raw and obfuscated IP hosts, IDN / Punycode decoding, mixed-script and whole-script homographs, brand
lookalikes against a small curated list, URL shorteners, redirect parameters, executable downloads,
unusual ports, deep subdomains, percent-encoding tricks and credential-themed wording. Sensitive
parameter values and user-info passwords are masked before anything is stored or displayed.
"""

import ipaddress
import re
import unicodedata
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

from app.services.qr.common import escape_for_display, hidden_chars, levenshtein, make_indicator

URL_METHOD_VERSION = "qr-url-rules-1"
MAX_URL_LENGTH = 4096

DANGEROUS_SCHEMES = frozenset({"javascript", "vbscript", "data", "file", "blob", "jar"})
WEB_SCHEMES = frozenset({"http", "https"})
SCHEME_RE = re.compile(r"^([A-Za-z][A-Za-z0-9+.\-]{0,31}):")
BARE_HOST_RE = re.compile(r"^(?:www\.)?[^\s/:?#@]+\.[^\s/:?#@]{2,}(?:[/:?#]\S*)?$", re.IGNORECASE)

# Multi-label public suffixes used to find the registrable domain (no network list is fetched).
MULTI_LABEL_SUFFIXES = frozenset({
    "co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk", "ltd.uk", "plc.uk", "net.uk",
    "com.au", "net.au", "org.au", "edu.au", "gov.au",
    "com.bd", "net.bd", "org.bd", "gov.bd", "edu.bd", "ac.bd", "info.bd", "mil.bd",
    "co.in", "net.in", "org.in", "gov.in", "ac.in", "edu.in", "firm.in", "gen.in", "ind.in",
    "com.pk", "net.pk", "org.pk", "gov.pk", "edu.pk",
    "co.jp", "ne.jp", "or.jp", "ac.jp", "go.jp",
    "com.br", "net.br", "org.br", "gov.br", "com.cn", "net.cn", "org.cn", "gov.cn", "com.hk", "com.tw",
    "com.sg", "edu.sg", "gov.sg", "com.my", "gov.my", "co.id", "or.id", "go.id", "com.ph", "gov.ph",
    "co.th", "in.th", "go.th", "com.vn", "gov.vn", "co.kr", "or.kr", "com.np", "com.lk", "gov.lk",
    "co.nz", "org.nz", "govt.nz", "co.za", "org.za", "gov.za", "com.tr", "gov.tr", "com.sa", "gov.sa",
    "com.eg", "gov.eg", "com.ng", "gov.ng", "co.ke", "com.mx", "gob.mx", "com.ar", "gob.ar",
})

# Curated brand list: lowercase brand token -> official registrable domains. Deliberately small and
# limited to domains we are confident about; anything not listed is simply not checked.
BRANDS: dict[str, frozenset[str]] = {
    "paypal": frozenset({"paypal.com", "paypal.me"}),
    "google": frozenset({"google.com", "google.com.bd", "google.co.in", "google.co.uk", "goo.gl", "g.co",
                         "googleapis.com", "googleusercontent.com", "gstatic.com"}),
    "gmail": frozenset({"gmail.com", "google.com"}),
    "microsoft": frozenset({"microsoft.com", "live.com", "office.com", "outlook.com", "microsoftonline.com"}),
    "outlook": frozenset({"outlook.com", "live.com", "office.com", "microsoft.com"}),
    "office365": frozenset({"office.com", "microsoft.com", "office365.com"}),
    "apple": frozenset({"apple.com", "icloud.com"}),
    "icloud": frozenset({"icloud.com", "apple.com"}),
    "facebook": frozenset({"facebook.com", "fb.com", "fb.me", "meta.com"}),
    "instagram": frozenset({"instagram.com"}),
    "whatsapp": frozenset({"whatsapp.com", "wa.me", "whatsapp.net"}),
    "amazon": frozenset({"amazon.com", "amazon.co.uk", "amazon.in", "amazon.de", "amazon.co.jp", "amzn.to", "a.co",
                         "amazonaws.com"}),
    "netflix": frozenset({"netflix.com"}),
    "linkedin": frozenset({"linkedin.com", "lnkd.in"}),
    "dropbox": frozenset({"dropbox.com"}),
    "binance": frozenset({"binance.com"}),
    "coinbase": frozenset({"coinbase.com"}),
    "metamask": frozenset({"metamask.io"}),
    "fedex": frozenset({"fedex.com"}),
    "bkash": frozenset({"bkash.com"}),
    "nagad": frozenset({"nagad.com.bd"}),
    "bracbank": frozenset({"bracbank.com"}),
    "dutchbanglabank": frozenset({"dutchbanglabank.com"}),
    "sonalibank": frozenset({"sonalibank.com.bd"}),
    "islamibank": frozenset({"islamibankbd.com"}),
}

URL_SHORTENERS = frozenset({
    "bit.ly", "bitly.com", "tinyurl.com", "t.co", "goo.gl", "ow.ly", "is.gd", "v.gd", "buff.ly", "rebrand.ly",
    "cutt.ly", "shorturl.at", "tiny.cc", "rb.gy", "t.ly", "bl.ink", "lnkd.in", "qrco.de", "s.id", "adf.ly",
    "shorte.st", "tr.im", "x.co", "soo.gd", "clck.ru", "u.to", "trib.al", "amzn.to", "short.io", "y2u.be",
})

EXECUTABLE_EXTENSIONS = (".apk", ".aab", ".xapk", ".exe", ".msi", ".scr", ".bat", ".cmd", ".com", ".ps1",
                         ".vbs", ".jar", ".dmg", ".pkg", ".ipa", ".mobileconfig", ".hta", ".lnk")
SENSITIVE_PARAMS = frozenset({
    "password", "passwd", "pass", "pwd", "secret", "token", "access_token", "id_token", "refresh_token",
    "auth", "authorization", "apikey", "api_key", "key", "session", "sessionid", "sid", "otp", "pin",
    "code", "signature", "sig", "jwt", "client_secret",
})
CREDENTIAL_WORDS = ("login", "log-in", "signin", "sign-in", "verify", "verification", "account", "secure",
                    "update", "wallet", "password", "unlock", "suspend", "confirm", "billing", "banking",
                    "payment", "kyc", "reward", "refund", "prize")
REDIRECT_RE = re.compile(r"(?:https?:|https?%3a|%2f%2f)", re.IGNORECASE)

# Characters from other scripts that render like Latin letters (subset of Unicode confusables).
CONFUSABLES = {
    # Cyrillic
    "а": "a", "в": "b", "е": "e", "ё": "e", "һ": "h", "і": "i", "ї": "i", "ј": "j", "к": "k", "ӏ": "l",
    "м": "m", "н": "h", "о": "o", "р": "p", "с": "c", "т": "t", "у": "y", "х": "x", "ѕ": "s", "ԁ": "d",
    "ԛ": "q", "ԝ": "w", "ɡ": "g", "ү": "y", "ʏ": "y",
    # Greek
    "α": "a", "β": "b", "ε": "e", "η": "n", "ι": "i", "κ": "k", "ν": "v", "ο": "o", "ρ": "p", "τ": "t",
    "υ": "u", "χ": "x", "ω": "w", "ϲ": "c",
    # Armenian / other
    "օ": "o", "ս": "u", "ո": "n", "հ": "h", "ց": "g", "զ": "q", "ı": "i", "ȷ": "j", "ⅼ": "l", "ℓ": "l",
    # digits used as letters
    "0": "o", "1": "l", "3": "e", "5": "s", "7": "t", "@": "a", "$": "s",
}
CONFUSABLE_SCRIPTS = frozenset({"CYRILLIC", "GREEK", "ARMENIAN", "CHEROKEE", "COPTIC"})

LIMIT_HEURISTIC = ("Heuristic based only on the URL text; it does not show whether the site is malicious, and "
                   "legitimate sites can trigger it.")


# --------------------------------------------------------------------------------------- helpers


def _script(ch: str) -> str | None:
    if not ch.isalpha():
        return None
    try:
        return unicodedata.name(ch).split(" ")[0]
    except ValueError:
        return "UNKNOWN"


def skeleton(label: str) -> str:
    """Lowercase ASCII 'skeleton' of a label: NFKD, strip accents, map confusables and look-alike digits."""
    decomposed = unicodedata.normalize("NFKD", label.casefold())
    return "".join(CONFUSABLES.get(c, c) for c in decomposed if not unicodedata.combining(c))


def _letters_skeleton(label: str) -> str:
    """Skeleton without the digit substitutions (used to decide whether non-Latin letters imitate Latin)."""
    decomposed = unicodedata.normalize("NFKD", label.casefold())
    out = []
    for c in decomposed:
        if unicodedata.combining(c):
            continue
        out.append(CONFUSABLES.get(c, c) if not c.isdigit() and c not in "@$" else c)
    return "".join(out)


def parse_ipv4_loose(host: str) -> tuple[str | None, bool]:
    """Parse IPv4 the way browsers do (1–4 parts; decimal, 0x-hex or 0-octal). Returns (ip, obfuscated)."""
    if not host or not re.fullmatch(r"[0-9a-fA-FxX.]+", host):
        return None, False
    parts = host.split(".")
    if not 1 <= len(parts) <= 4 or any(p == "" for p in parts):
        return None, False
    values: list[int] = []
    plain = True
    for p in parts:
        try:
            if p.lower().startswith("0x"):
                if len(p) == 2:
                    return None, False
                values.append(int(p[2:], 16))
                plain = False
            elif len(p) > 1 and p.startswith("0"):
                values.append(int(p, 8))
                plain = False
            elif p.isdigit():
                values.append(int(p))
            else:
                return None, False
        except ValueError:
            return None, False
    *head, last = values
    if any(v > 255 for v in head) or last >= 256 ** (5 - len(values)):
        return None, False
    number = 0
    for v in head:
        number = number * 256 + v
    number = number * (256 ** (5 - len(values))) + last
    if len(values) != 4:
        plain = False
    return str(ipaddress.IPv4Address(number)), not plain


def registrable_domain(labels: list[str]) -> str:
    if len(labels) >= 3 and ".".join(labels[-2:]) in MULTI_LABEL_SUFFIXES:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:]) if len(labels) >= 2 else ".".join(labels)


def _host_labels(host: str) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    """Return (unicode_labels, ascii_labels, problems) for a hostname."""
    uni, asc, problems = [], [], []
    for label in host.split("."):
        if label.startswith("xn--"):
            try:
                decoded = label[4:].encode("ascii").decode("punycode")
            except (UnicodeError, ValueError):
                problems.append({"label": label, "issue": "invalid_punycode"})
                uni.append(label)
                asc.append(label)
                continue
            if decoded.isascii():
                problems.append({"label": label, "issue": "ascii_punycode"})
            uni.append(decoded)
            asc.append(label)
        elif label.isascii():
            uni.append(label)
            asc.append(label)
        else:
            uni.append(label)
            try:
                asc.append("xn--" + label.encode("punycode").decode("ascii"))
            except UnicodeError:
                problems.append({"label": label, "issue": "unencodable_label"})
                asc.append(label)
    return uni, asc, problems


def mask_url(url: str) -> tuple[str, bool]:
    """Mask user-info passwords and sensitive query/fragment values. Returns (masked, changed)."""
    changed = False
    try:
        parts = urlsplit(url)
    except ValueError:
        return url, False
    netloc = parts.netloc
    if "@" in netloc:
        userinfo, _, hostport = netloc.rpartition("@")
        if ":" in userinfo:
            user = userinfo.split(":", 1)[0]
            netloc = f"{user}:••••••••@{hostport}"
            changed = True

    def _mask_pairs(text: str) -> str:
        nonlocal changed
        out = []
        for pair in text.split("&"):
            name, sep, value = pair.partition("=")
            if sep and value and name.strip().lower() in SENSITIVE_PARAMS:
                out.append(f"{name}=••••••••")
                changed = True
            else:
                out.append(pair)
        return "&".join(out)

    query = _mask_pairs(parts.query) if parts.query else parts.query
    fragment = _mask_pairs(parts.fragment) if parts.fragment and "=" in parts.fragment else parts.fragment
    if not changed:
        return url, False
    return urlunsplit((parts.scheme, netloc, parts.path, query, fragment)), True


def find_embedded_urls(text: str) -> list[str]:
    found = re.findall(r"(?:https?://|www\.)[^\s<>\"'`]+", text or "", flags=re.IGNORECASE)
    out: list[str] = []
    for u in found:
        u = u.rstrip(".,;:!?)]}")
        if u not in out:
            out.append(u)
    return out[:10]


def looks_like_url(text: str) -> bool:
    candidate = (text or "").strip()
    if not candidate or len(candidate) > MAX_URL_LENGTH or any(c.isspace() for c in candidate):
        return False
    match = SCHEME_RE.match(candidate)
    if match:
        scheme = match.group(1).lower()
        return scheme in WEB_SCHEMES or scheme in DANGEROUS_SCHEMES or candidate[match.end():].startswith("//") \
            or scheme in ("intent", "ftp", "ftps", "ws", "wss", "market", "itms-apps", "itms-services")
    return bool(BARE_HOST_RE.match(candidate))


# --------------------------------------------------------------------------------------- analysis


def analyze_url(raw: str, *, source: str = "payload") -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Analyze one URL string offline. Returns (url_record, indicators)."""
    text = (raw or "")[:MAX_URL_LENGTH]
    indicators: list[dict[str, Any]] = []

    def add(code, severity, title, evidence, explanation, limitation=LIMIT_HEURISTIC):
        indicators.append(make_indicator(code, severity, title, evidence, explanation,
                                         source=source, limitation=limitation))

    hidden = hidden_chars(text)
    if hidden:
        add("hidden_characters", "high", "Hidden or direction-changing characters in the link",
            ", ".join(hidden),
            "Invisible or right-to-left control characters can make a link display differently from where it "
            "actually goes.", limitation="These characters are rarely legitimate inside a link.")
    stripped = text.strip()
    if any(c.isspace() for c in stripped):
        add("whitespace_in_url", "low", "Whitespace inside the link", "contains spaces or line breaks",
            "Apps may cut the link at the space, so the destination can differ from what is displayed.")

    scheme_match = SCHEME_RE.match(stripped)
    scheme = scheme_match.group(1).lower() if scheme_match else None
    parse_target = stripped if scheme else "http://" + stripped
    masked, was_masked = mask_url(stripped)
    record: dict[str, Any] = {
        "display_url": escape_for_display(masked),
        "scheme": scheme,
        "host_unicode": None,
        "host_ascii": None,
        "registrable_domain": None,
        "is_ip_host": False,
        "port": None,
        "masked": was_masked,
        "openable_url": None,
        "open_blocked_reason": None,
        "source": source,
    }

    if scheme is None:
        add("missing_scheme", "low", "No scheme (http/https) given", escape_for_display(stripped[:80]),
            "Scanner apps may open this as an unencrypted http:// link.",
            limitation="Many printed QR codes omit the scheme; this is weak on its own.")
    elif scheme in DANGEROUS_SCHEMES:
        add("dangerous_scheme", "high", f"Dangerous link type: {scheme}:", f"{scheme}:",
            f"A {scheme}: link can run code or open local data instead of visiting a web page.",
            limitation="Legitimate QR codes practically never use this scheme.")
        record["open_blocked_reason"] = f"{scheme}: links are never opened."
        return record, indicators
    elif scheme == "http":
        add("plain_http", "low", "Unencrypted connection (http)", "http://",
            "Data sent to an http:// site can be read or changed in transit.",
            limitation="Many harmless sites still use http; this is weak on its own.")
    elif scheme not in WEB_SCHEMES:
        add("app_scheme", "low", f"Opens another app or protocol ({scheme}:)", f"{scheme}:",
            "This link does not open a normal web page; it hands control to another app or protocol.")
        record["open_blocked_reason"] = "Only http and https links can be opened from TrustMatrix."

    try:
        parts = urlsplit(parse_target)
        port = parts.port
        host = (parts.hostname or "").rstrip(".")
    except ValueError:
        add("malformed_url", "medium", "Malformed link", escape_for_display(stripped[:80]),
            "The link could not be parsed as a valid URL, so its destination is unclear.")
        record["open_blocked_reason"] = "The link could not be parsed."
        return record, indicators

    if "@" in parts.netloc:
        userinfo = parts.netloc.rpartition("@")[0]
        add("userinfo_trick", "high", "Text before '@' hides the real destination",
            f"real host: {host}; text before '@': {escape_for_display(userinfo.split(':')[0][:60])}",
            "Everything before '@' in a link is ignored for navigation, so a link can start with a trusted name "
            "and still go somewhere else.", limitation="Legitimate links almost never contain user-info.")
    if "%" in parts.netloc:
        add("encoded_host", "medium", "Percent-encoded characters in the host", escape_for_display(parts.netloc[:80]),
            "Encoding characters in the host name can disguise the destination.")

    record["port"] = port
    if port is not None and port not in (80, 443):
        add("unusual_port", "low", f"Unusual port {port}", f":{port}",
            "Most public websites use the default web ports; a custom port is unusual for consumer links.")

    if not host:
        if scheme in WEB_SCHEMES or scheme is None:
            add("missing_host", "medium", "Link has no host name", escape_for_display(stripped[:80]),
                "The destination of this link cannot be determined.")
            record["open_blocked_reason"] = "The link has no host name."
        return record, indicators

    # IP literals (including obfuscated IPv4 forms).
    ip_value, obfuscated = parse_ipv4_loose(host)
    if ip_value is None:
        try:
            ip_value = str(ipaddress.ip_address(host))
        except ValueError:
            ip_value = None
    if ip_value is not None:
        record["is_ip_host"] = True
        record["host_unicode"] = record["host_ascii"] = ip_value
        if obfuscated:
            add("obfuscated_ip", "high", "IP address written in a disguised form", f"{host} = {ip_value}",
                "Writing an IP address in decimal, hex or octal form is a common way to hide the destination.",
                limitation="Legitimate links essentially never use this form.")
        else:
            add("raw_ip_host", "medium", "Link points to a raw IP address", ip_value,
                "Legitimate organisations normally use domain names; a bare IP address hides who runs the server.")
        ip_obj = ipaddress.ip_address(ip_value)
        if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved:
            add("local_network_target", "medium", "Link targets a local or private network address", ip_value,
                "Private and loopback addresses reach devices on your own network (for example a router admin "
                "page), not a public website.")
    else:
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
            add("local_network_target", "medium", "Link targets a local network name", host,
                "Local host names reach devices on your own network, not a public website.")
        uni_labels, asc_labels, problems = _host_labels(host)
        record["host_unicode"] = ".".join(uni_labels)
        record["host_ascii"] = ".".join(asc_labels).lower()
        reg_ascii = registrable_domain([label.lower() for label in asc_labels])
        reg_unicode = registrable_domain(uni_labels)
        record["registrable_domain"] = reg_ascii
        for problem in problems:
            if problem["issue"] == "invalid_punycode":
                add("invalid_punycode", "high", "Invalid internationalized (Punycode) label", problem["label"],
                    "This label cannot be decoded, so the displayed and actual host may differ.")
            elif problem["issue"] == "ascii_punycode":
                add("malformed_idn", "medium", "Malformed internationalized (Punycode) label", problem["label"],
                    "An xn-- label that decodes to plain ASCII is not a valid internationalized name.")

        is_idn = any(not label.isascii() for label in uni_labels)
        homograph_found = False
        for label in uni_labels:
            if label.isascii():
                continue
            scripts = {s for s in (_script(c) for c in label) if s}
            if "LATIN" in scripts and scripts & CONFUSABLE_SCRIPTS:
                add("mixed_script_homograph", "high", "Host mixes Latin with look-alike letters from another script",
                    f"{escape_for_display(label)} (scripts: {', '.join(sorted(scripts))})",
                    "Mixing scripts lets a host look identical to a familiar name while being a different domain.",
                    limitation="Legitimate domains very rarely mix Latin with Cyrillic, Greek or Armenian letters.")
                homograph_found = True
            elif scripts and scripts <= CONFUSABLE_SCRIPTS:
                look = _letters_skeleton(label)
                if look.isascii() and look.replace("-", "").isalnum():
                    add("whole_script_homograph", "high", "Host is written entirely in look-alike letters",
                        f"{escape_for_display(label)} looks like '{look}'",
                        "Every letter imitates a Latin letter, so the host reads like a different, familiar name.",
                        limitation="Genuine domains in these scripts can exist; check the decoded (xn--) form.")
                    homograph_found = True
        if is_idn and not homograph_found:
            add("internationalized_domain", "info", "Internationalized domain name (IDN)",
                f"{escape_for_display(record['host_unicode'])} = {record['host_ascii']}",
                "The host contains non-Latin characters. Compare the decoded xn-- form with the site you expect.",
                limitation="Internationalized names (for example Bangla domains) are normal and legitimate.")

        # Brand lookalikes (curated list only).
        sld_unicode = reg_unicode.split(".")[0]
        sld = reg_ascii.split(".")[0]
        sld_skeleton = skeleton(sld_unicode)
        subdomain_labels = [label.lower() for label in uni_labels[: max(0, len(uni_labels) - len(reg_unicode.split(".")))]]
        for brand, official in BRANDS.items():
            if reg_ascii in official:
                continue
            if sld_skeleton == brand and sld_unicode.lower() != brand:
                add("brand_lookalike", "high", f"Domain imitates '{brand}' with look-alike characters",
                    f"{escape_for_display(reg_unicode)} reads as '{brand}'",
                    f"The domain is visually similar to {brand} but is not one of its known official domains.",
                    limitation="Based on a small curated brand list; similar names can be coincidental.")
            elif sld == brand:
                add("brand_unlisted_domain", "medium", f"'{brand}' name on a domain not in its known official list",
                    reg_ascii,
                    f"{brand} is usually reached through {', '.join(sorted(official))}. This domain uses the name "
                    "with a different ending.",
                    limitation="The curated list is incomplete; some genuine regional domains will trigger this.")
            elif len(brand) >= 5 and (
                    1 <= levenshtein(sld_skeleton, brand, cap=2) <= (1 if len(brand) < 8 else 2)):
                add("typosquat_domain", "medium", f"Domain is one or two characters away from '{brand}'",
                    f"{reg_ascii} vs {sorted(official)[0]}",
                    "Typosquatting registers misspellings of well-known names to catch mistyped or misread links.",
                    limitation="Short or common words can be coincidentally close to a brand name (false positive).")
            elif len(brand) >= 5 and brand in sld_skeleton:
                add("brand_in_domain", "medium", f"'{brand}' embedded in an unrelated domain name", reg_ascii,
                    f"The domain contains '{brand}' but is not one of its known official domains.",
                    limitation="Resellers, fan sites and partners sometimes use brand names legitimately.")
            elif any(brand in skeleton(label) for label in subdomain_labels if len(brand) >= 5):
                add("brand_in_subdomain", "high", f"'{brand}' used as a subdomain of an unrelated domain",
                    f"{escape_for_display(record['host_unicode'])} (actual domain: {reg_ascii})",
                    "Putting a brand name in front of another domain makes the link look official at a glance.",
                    limitation="Some services create subdomains named after customers; verify the actual domain.")

        if reg_ascii in URL_SHORTENERS or record["host_ascii"] in URL_SHORTENERS:
            add("url_shortener", "medium", "Shortened link hides the final destination", reg_ascii,
                "The real destination is not visible. TrustMatrix never follows links, so it was not expanded.",
                limitation="Shorteners are widely used legitimately; the destination is simply unknown.")
        extra_labels = len(asc_labels) - len(reg_ascii.split("."))
        if extra_labels >= 4:
            add("deep_subdomains", "low", f"{extra_labels} levels of subdomains", escape_for_display(record["host_unicode"]),
                "Long chains of subdomains are often used to push the real domain out of view on small screens.")

    path_and_query = parts.path + ("?" + parts.query if parts.query else "") + ("#" + parts.fragment if parts.fragment else "")
    if REDIRECT_RE.search(path_and_query):
        add("embedded_redirect", "medium", "Link carries another link inside it", escape_for_display(path_and_query[:120]),
            "A link inside the path or query is typical of redirects; the final destination may be a different site.",
            limitation="Many legitimate login and tracking links carry return addresses.")
    if "%25" in path_and_query:
        add("double_encoding", "low", "Double percent-encoding", "%25",
            "Encoding characters twice can hide words or slashes from simple filters.")
    lower_path = parts.path.lower()
    if lower_path.endswith(EXECUTABLE_EXTENSIONS):
        ext = "." + lower_path.rsplit(".", 1)[-1]
        add("executable_download", "high", f"Link downloads an app or program ({ext})", ext,
            "Installing apps or programs from a scanned link bypasses official app stores and their checks.",
            limitation="Some legitimate vendors distribute files directly; prefer the official store.")
    wording = sorted({w for w in CREDENTIAL_WORDS if w in (record["host_ascii"] or "") + lower_path})
    if wording:
        add("credential_wording", "low", "Account or payment wording in the link", ", ".join(wording[:5]),
            "Phishing links often use words like login, verify or wallet to create urgency.",
            limitation="Very common in legitimate links; weak on its own.")
    if len(stripped) > 200:
        add("long_url", "low", f"Very long link ({len(stripped)} characters)", f"{len(stripped)} characters",
            "Long links are harder to read and can hide the destination.")

    if record["open_blocked_reason"] is None:
        if scheme not in WEB_SCHEMES and scheme is not None:
            record["open_blocked_reason"] = "Only http and https links can be opened from TrustMatrix."
        elif was_masked:
            record["open_blocked_reason"] = "The link contains masked secrets and is not stored in openable form."
        elif hidden or any(c.isspace() for c in stripped):
            record["open_blocked_reason"] = "The link contains hidden characters or whitespace."
        elif "@" in parts.netloc:
            record["open_blocked_reason"] = "The link hides its destination with '@' and is not offered for opening."
        else:
            host_part = record["host_ascii"] if not record["is_ip_host"] or ":" not in record["host_ascii"] \
                else f"[{record['host_ascii']}]"
            netloc = host_part + (f":{port}" if port is not None else "")
            safe = "/%:@!$&'()*+,;=-._~"
            record["openable_url"] = urlunsplit((
                scheme or "http", netloc, quote(parts.path, safe=safe),
                quote(parts.query, safe=safe + "?"), quote(parts.fragment, safe=safe + "?"),
            ))
    return record, indicators
