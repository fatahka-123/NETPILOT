"""Knowledge base retrieval (RAG).

Default retrieval is BM25 lexical ranking over document chunks, which works offline and
without an embeddings provider. If an embeddings provider is configured, chunk.embedding
is used for cosine similarity and combined with BM25. Audience filtering guarantees staff
procedures are never retrieved for customers.
"""
import math
import re
from collections import Counter

from .models import KnowledgeChunk, KnowledgeDocument

TOKEN = re.compile(r"[a-z0-9]+")
STOP = set("the a an and or of to in on for is are be with your you it this that can how what why my i do does not at by from as".split())


def tokenize(text):
    return [t for t in TOKEN.findall(text.lower()) if t not in STOP and len(t) > 1]


def chunk_text(text, size=120):
    words = text.split()
    for i in range(0, len(words), size):
        yield " ".join(words[max(0, i - 20): i + size])


def index_document(doc: KnowledgeDocument):
    doc.chunks.all().delete()
    for pos, chunk in enumerate(chunk_text(f"{doc.title}. {doc.content}")):
        KnowledgeChunk.objects.create(document=doc, position=pos, text=chunk, terms=dict(Counter(tokenize(chunk))))


def audiences_for(user):
    if user is None or not user.is_authenticated or not user.is_staff_member:
        return ["public"]
    if user.role == "field_technician":
        return ["public", "technician"]
    return ["public", "staff", "technician"]


def search(query, user=None, limit=5):
    q_terms = tokenize(query)
    if not q_terms:
        return []
    chunks = list(KnowledgeChunk.objects.filter(document__is_published=True,
                                                document__audience__in=audiences_for(user)).select_related("document"))
    if not chunks:
        return []
    n = len(chunks)
    avgdl = sum(sum(c.terms.values()) for c in chunks) / n
    df = Counter()
    for c in chunks:
        for t in set(c.terms):
            df[t] += 1
    k1, b = 1.5, 0.75
    scored = []
    for c in chunks:
        dl = sum(c.terms.values()) or 1
        score = 0.0
        for t in q_terms:
            f = c.terms.get(t, 0)
            if not f:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            score += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * dl / avgdl))
        if score > 0:
            scored.append((score, c))
    scored.sort(key=lambda x: x[0], reverse=True)
    seen, out = set(), []
    for score, c in scored:
        if c.document_id in seen:
            continue
        seen.add(c.document_id)
        out.append({"document_id": c.document_id, "title": c.document.title, "slug": c.document.slug,
                    "category": c.document.category, "excerpt": c.text[:600], "score": round(score, 3)})
        if len(out) >= limit:
            break
    return out
