"""Rules for post types and for tidying titles and excerpts.

A post's type comes from, in order: the site's own label (its category, section or
content type), then an unmistakable word in the title, else "news". Everything is
matched as whole words or whole labels. Loose matching once hid every "Transparency
International" headline as a job ("intern") and turned "Public Procurement" into a
publication, so when in doubt a post stays "news".
"""
import re

# Whole category names / URL sections / WordPress content types, lower case.
LABELS = {
    "job": r"jobs?|careers?|vacanc(y|ies)|vacatures?|karriere|stellen(angebote?|ausschreibung(en)?)?|internships?|lavora[ -]con[ -]noi|zaposlitev|zapošljavanje|állás(ok)?|praktikplats(er)?",
    "press_release": r"press[ -]releases?|pressemitteilung(en)?|pressemeddelelser?|pressmeddelanden?|persberichten?|comunicati[ -]stampa|communiqués?([ -]de[ -]presse)?|comunicados?([ -]de[ -](prensa|imprensa))?|comunicate([ -]de[ -]pres[aă])?|priop[cć]enj[ae]|sao(p|pš|ps)tenja([ -]za[ -]medije)?|izvještaji za medije|sporočila za (medije|javnost)|pressiteated|pranešimai spaudai|tiskové zprávy|tlačové správy|sajtóközlemény(ek)?|δελτί[αο] τύπου|соопштенија|basın (açıklamaları|bültenleri)|komunikata([ -]p[eë]r[ -]media)?",
    "media": r"podcasts?|podkasti?|videos?|(photo )?galler(y|ies)|in[ -]the[ -]media|media[ -]coverage|u[ -]medijima|presseschau|медиите за нас|медии 20\d\d",
    "event": r"events?|eventos|eventi|évènements|événements|evenimente|veranstaltung(en)?|begivenheder|evenemang|evenementen|renginiai|kalendorius|mec-events|akce|podujatia|rendezvények|üritused|pasākumi|dogodki|događaji|događanja|konferencije|najave|εκδηλώσεις|събития|настани|etkinlikler|agenda",
    "publication": r"publications?|publicaties|publikationen|publikationer|publikacij[ae]|publikacijos|publicaciones|publicações|pubblicazioni|publica[tț]ii|publikime[t]?|publikácie|publikace|publikācijas|publikatsioonid|kiadványok|публикации( 20\d\d)?|публикации|εκδόσεις|yayınlar|reports?|rapports?|rapporten|rapporter|berichte|informes|relat[oó]rios|rapoarte|raporte[t]?|izvještaji|izveštaji|studie[ns]?|analyses|radovi|resurse|ti_resurse",
    "opinion": r"blogs?( - .*)?|opinions?|opinie|opinión|opinião|opinioni|kommentare?|komentari|kolumne[n]?|columns?|op-eds?|interviews?|intervjui|мнения|στήλες|vélemény",
    "campaign": r"campaigns?|kampagnen?|kampanjer?|kampanje|campañas|campanhas|campanii|petitions?",
}
# Unmistakable words in a title. Order matters: the first match wins.
TITLES = [
    ("job", r"job (offer|opening|opportunity|vacancy|advert)s?|vacancy (notice|announcement)|(we are|we're|is|now) hiring|call for interns|internship (offer|opportunity|position|program(me)?)s?|stellen(angebot|ausschreibung)|vacature|offre d.emploi|offre de stage|oferta de empleo|álláshirdetés|állásajánlat|iş ilanı|traineeships?|konkurs za posao|natječaj za radno mjesto|oglas za posao"),
    ("press_release", r"press release|pressemitteilung|pressmeddelande|pressemeddelelse|persbericht|comunicato stampa|communiqué( de presse)?|comunicado|comunicat de pres[aă]|saopštenje|priopćenje|sajtóközlemény|tisková zpráva|tlačová správa|δελτίο τύπου(?=\b|_)|соопштение"),
    ("media", r"podcast|^(film|video|watch):"),
    ("opinion", r"interview|intervju|op-ed|kommentar|kommentár"),
    ("publication", r"factsheet|(new|annual|project) report|report:|study|research:|policy brief|toolkit|handbook|guidebook|studie|bericht|leitfaden|rapport|guide pour|estudio|informe|relatório|raport|raportul|ghid(ul|uri)?|publikācija|pētījums|izvještaj|izveštaj|publikacija|analize|analiza|studija|priručnik|kutatás(unk|a)?|tanulmány|jelentésünk|studii|доклад|изследване|извештај|анализа|έκθεση|μελέτη|raporti|manual"),
    ("event", r"einladung|veranstaltung|konferenz|webinar(s|i|as|ium)?|seminar(s|ium|ium)?|workshops?|conference|roundtable|round table|save the date|join us|inbjudan|konferens|konferencia|konferenciju|konferencija|konference|konferencijas?|conferința|conferenza|convegno|conférence|colloque|conferencia|conferência|encuentro|taller(es)?|festival|rendezvény|invitație|pozvánka|invitation|uitnodiging|invito|invitación|ημερίδα|εκδήλωση|συνέδριο|конференция|конференција|работилница|покана|покана|kviečiame|susitikimas|konferansı|çalıştay|konferenca|konferencën"),
    ("campaign", r"giving tuesday|petition|peticija|peticija|petizione|petición|petição|donate|crowdfunding"),
]
LABELS = {k: re.compile(rf"(?:{v})$") for k, v in LABELS.items()}
TITLES = [(k, re.compile(rf"(?<!\w)(?:{v})(?!\w)" if "τύπου" not in v else rf"(?<!\w)(?:{v})(?![^\W_])")) for k, v in TITLES]
LABEL_ORDER = ["job", "press_release", "media", "event", "publication", "opinion", "campaign"]
TI_EVENT_DATE = re.compile(r"Datum:\s*\d{2}\.\d{2}\.[\d.]*\s+\d{2}:\d{2} Uhr")   # event header on transparency.de


def classify(source, categories, path, title, text=""):
    labels = [source or ""] + list(categories or []) + path.strip("/").split("/")[:-1]
    labels = [l.strip().lower() for l in labels if l]
    for kind in LABEL_ORDER:
        if any(LABELS[kind].match(l) for l in labels):
            return kind
    title = (title or "").lower()
    for kind, rx in TITLES:
        if rx.search(title):
            return kind
    if re.search(r"(^|-)interview(-|$)", path.rstrip("/").rsplit("/", 1)[-1]):
        return "opinion"
    if TI_EVENT_DATE.search((text or "")[:600]):
        return "event"
    return "news"


# What the feed takes from a source that writes about everything (the European Commission).
CORE = re.compile(r"rule[- ]of[- ]law|corruption|judicial (?:independence|reform|system)|independen\w+ (?:of )?(?:the )?judiciary|judiciary|"
                  r"media (?:freedom|pluralism)|press freedom|SLAPP|checks and balances|conditionality regulation|Article 7(?: TEU|\(1\)| procedure)|civic space", re.I)
HEADLINE = re.compile(CORE.pattern + r"|whistle-?blow|democracy shield|civil society", re.I)


def on_topic(headline, text=""):
    """About the rule of law: the headline says so, or the text keeps coming back to it (3 mentions per 1,000 words)."""
    hits = len(CORE.findall(text or ""))
    return bool(HEADLINE.search(headline or "")) or (hits >= 3 and hits * 1000 >= 3 * len(text.split()))


def is_calendar(source, url):
    return source == "mec-events" or "/kalendorius/" in url


SHORTCODE = re.compile(r"\[/?(?:vc|et|fusion|av|elementor|wpb|caption|gallery|embed)(?:_[a-z0-9_]+)?(?:\s[^\[\]]*)?\]")


def strip_shortcodes(text):
    """Page-builder markup that WordPress returns unrendered, e.g. [vc_row] or [et_pb_section …]."""
    text = re.sub(r"\[et_pb_[^\]]*\{\}[^\]]*\]", " ", text or "")
    return SHORTCODE.sub(" ", text)


def full_text(text, lead=""):
    """The whole article: with the opening paragraph some sites keep apart, and without a second copy of everything."""
    lines = [x.strip() for x in (text or "").split("\n")]
    filled = [x for x in lines if x]
    if len(filled) >= 8 and len(set(filled)) <= 0.6 * len(filled):      # Moldova prints its pages twice (desktop and phone)
        text = "\n\n".join(dict.fromkeys(filled))
    squash = lambda t: re.sub(r"\W+", "", t or "").lower()
    lead = (lead or "").strip()
    cut_off = re.search(r"(\[?(…|\.\.\.|&hellip;)\]?|[^.!?:)\"”“»])$", lead)
    if len(lead.split()) >= 12 and not cut_off and squash(lead)[:60] not in squash(text):
        text = f"{lead}\n\n{text or ''}"
    return (text or "").strip()


def clean_title(title, organisation=""):
    title = re.sub(r"\s+", " ", title or "").strip()
    names = r"Transparency International(?: [\w.]+){0,3}|TI [A-Z]\w+"
    if organisation:
        names += "|" + re.escape(organisation)
    short = re.sub(rf"\s+[-–—|]\s+(?:{names})\s*$", "", title)
    return short if len(short) > 12 else title


def _letters(s):
    return [(i, c) for i, c in enumerate(s.lower()) if c.isalnum()]


def clean_excerpt(text, title=""):
    """Drop builder markup, cookie notices, a repeated headline and page furniture at the start."""
    text = re.sub(r"\s+", " ", strip_shortcodes(text)).strip()
    if re.match(r"(Informuojame, kad šioje svetainėje|(This|Our) (web)?site uses cookies|We use cookies|Sie sehen gerade einen Platzhalterinhalt)", text):
        return ""
    want = [c for _, c in _letters(title)]
    for _ in range(2):          # some sites print the headline twice
        have = _letters(text)
        if len(want) < 8 or [c for _, c in have[:len(want)]] != want:
            break
        text = text[have[len(want) - 1][0] + 1:].lstrip(" ?!.:;,|–—-\"”“»…)")
    text = re.sub(r"^Datum kreiranja: \w+, \d{1,2} \w+ \d{4}\s*", "", text)
    return re.sub(r"\s*(\[(…|\.\.\.|&hellip;)\])\s*$", "…", text).strip()
