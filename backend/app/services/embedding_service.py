"""Local, deterministic text embeddings via feature hashing.

Anthropic does not offer an embeddings endpoint, and the demo must work offline,
so we embed with a hashed bag of word unigrams, bigrams and character 4-grams.
Character n-grams make the vectors robust to German inflection and compounds
("Rekursion" / "rekursiv", "Laufzeitanalyse" / "Laufzeit").
Vectors are L2-normalised, so pgvector cosine distance works directly.
"""

import hashlib
import math
import re
import unicodedata
from collections import Counter

import numpy as np

from app.core.config import get_settings

_RAW_STOPWORDS = (
    """
    a an and are as at be but by can do does for from how i if in into is it its me my not of on or so that the
    their then there these this to was we what when where which why will with you your
    aber alle als also am an auch auf aus bei bin bis bitte da damit dann das dass dem den der des die dies diese
    dieser dieses doch dort du durch ein eine einem einen einer eines er es etwa euch für gibt hat hier ich ihr im
    in ist ja jetzt kann kein keine man mehr mich mir mit muss nach nicht noch nur ob oder sich sie sind so über um
    und uns unter vom von vor war was weil welche welcher wenn wer wie wieso wir wird wo wurde zu zum zur zwischen
    warum genau eigentlich verstehe verstehen versteh kapiere irgendwie immer man mal schon sehr gut
    """.split()
)
_SUFFIXES = ("ungen", "ung", "en", "er", "es", "em", "e", "s", "ing", "ed")
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


def normalize(text: str) -> str:
    text = text.lower().translate(_UMLAUTS)
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch))


_STOPWORDS = {normalize(w) for w in _RAW_STOPWORDS}


def _stem(token: str) -> str:
    if len(token) <= 4:
        return token
    for suffix in _SUFFIXES:
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: -len(suffix)]
    return token


def tokenize(text: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", normalize(text))
    return [_stem(t) for t in tokens if t not in _STOPWORDS and (len(t) > 1 or t.isdigit())]


def _features(text: str) -> Counter:
    tokens = tokenize(text)
    feats: Counter = Counter()
    for tok in tokens:
        feats[f"w:{tok}"] += 1.0
        padded = f"#{tok}#"
        for i in range(len(padded) - 3):
            feats[f"c:{padded[i:i + 4]}"] += 0.25
    for a, b in zip(tokens, tokens[1:], strict=False):
        feats[f"b:{a}_{b}"] += 0.5
    return feats


def _bucket(feature: str, dim: int) -> tuple[int, float]:
    digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
    value = int.from_bytes(digest, "little")
    return value % dim, 1.0 if (value >> 63) & 1 else -1.0


def embed(text: str) -> list[float]:
    dim = get_settings().embedding_dim
    vec = np.zeros(dim, dtype=np.float32)
    for feature, count in _features(text).items():
        idx, sign = _bucket(feature, dim)
        vec[idx] += sign * (1.0 + math.log(count)) if count >= 1 else sign * count
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec.tolist()


def embed_many(texts: list[str]) -> list[list[float]]:
    return [embed(t) for t in texts]


def cosine(a, b) -> float:
    a, b = np.asarray(a, dtype=np.float32), np.asarray(b, dtype=np.float32)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(a @ b / denom) if denom else 0.0


def keywords(texts: list[str], top: int = 5) -> list[str]:
    """Most frequent content words (original surface form) across texts."""
    counts: Counter = Counter()
    surface: dict[str, str] = {}
    for text in texts:
        for word in re.findall(r"[A-Za-zÄÖÜäöüß][A-Za-zÄÖÜäöüß0-9-]{3,}", text):
            key = _stem(normalize(word))
            if key in _STOPWORDS or normalize(word) in _STOPWORDS:
                continue
            counts[key] += 1
            surface.setdefault(key, word)
    return [surface[k] for k, _ in counts.most_common(top)]
