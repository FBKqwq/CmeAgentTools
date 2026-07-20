"""症状归一化：对齐 Java SymptomNormalize（精确匹配 + TF-IDF 余弦相似度）。"""

from __future__ import annotations

import math
from typing import Any

import httpx

from app.config import get_settings


class SymptomNormalize:
    def __init__(self) -> None:
        self.standard_symptoms: list[str] = []
        self.tfidf_cache: dict[str, dict[str, float]] = {}
        self.vocabulary: list[str] = []
        self.idf_map: dict[str, float] = {}
        self._loaded = False

    def ensure_loaded(self) -> None:
        if not self._loaded:
            self.load_standard_symptoms()
            self._loaded = True

    def normalize(self, symptom: str | None) -> str | None:
        self.ensure_loaded()
        if not symptom or not symptom.strip():
            return None
        symptom = symptom.strip()
        exact = self.exact_match(symptom)
        if exact:
            return exact
        return self.semantic_match(symptom)

    def normalize_with_detail(self, symptom: str | None) -> list[dict[str, Any]]:
        self.ensure_loaded()
        if not symptom or not symptom.strip():
            return []
        symptom = symptom.strip()

        exact = self.exact_match(symptom)
        if exact:
            return [{"symptom": exact, "similarity": 1.0, "matchType": "exact"}]

        results = self.semantic_match_with_scores(symptom)
        for item in results:
            item["matchType"] = "semantic"
        return results

    def exact_match(self, symptom: str) -> str | None:
        for std in self.standard_symptoms:
            if std == symptom:
                return std
        for std in self.standard_symptoms:
            if std in symptom or symptom in std:
                return std
        return None

    def semantic_match(self, symptom: str) -> str | None:
        results = self.semantic_match_with_scores(symptom)
        if results:
            return str(results[0]["symptom"])
        return None

    def semantic_match_with_scores(self, symptom: str) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        symptom_tf = self.compute_tf(symptom)
        symptom_vec = self.compute_tfidf_vector(symptom_tf)

        for std in self.standard_symptoms:
            std_tf = self.tfidf_cache.get(std)
            if std_tf is None:
                std_tf = self.compute_tf(std)
                self.tfidf_cache[std] = std_tf
            similarity = self.cosine_similarity(symptom_vec, self.compute_tfidf_vector(std_tf))
            if similarity > 0:
                results.append({"symptom": std, "similarity": similarity})

        results.sort(key=lambda x: float(x["similarity"]), reverse=True)
        return results[:10]

    def tokenize(self, text: str) -> list[str]:
        tokens: list[str] = []
        chars = list(text)
        n = len(chars)
        for i in range(n):
            for j in range(i + 1, min(i + 4, n) + 1):
                tokens.append("".join(chars[i:j]))
        return tokens

    def compute_tf(self, text: str) -> dict[str, float]:
        tokens = self.tokenize(text)
        total = max(len(tokens), 1)
        tf: dict[str, float] = {}
        for token in tokens:
            tf[token] = tf.get(token, 0.0) + 1.0
        for key in tf:
            tf[key] /= total
        return tf

    def compute_tfidf_vector(self, tf: dict[str, float]) -> list[float]:
        vector: list[float] = []
        for word in self.vocabulary:
            vector.append(tf.get(word, 0.0) * self.idf_map.get(word, 0.0))
        return vector

    @staticmethod
    def cosine_similarity(v1: list[float], v2: list[float]) -> float:
        dot = sum(a * b for a, b in zip(v1, v2))
        norm1 = math.sqrt(sum(a * a for a in v1))
        norm2 = math.sqrt(sum(b * b for b in v2))
        if norm1 == 0 or norm2 == 0:
            return 0.0
        return dot / (norm1 * norm2)

    def load_standard_symptoms(self) -> None:
        settings = get_settings()
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.get(settings.standard_symptom_url)
                resp.raise_for_status()
                body = resp.json()
            data = body.get("data") if isinstance(body, dict) else None
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict) and item.get("name") is not None:
                        self.standard_symptoms.append(str(item["name"]))
            self.build_vocabulary_and_idf()
        except Exception as exc:  # noqa: BLE001
            print(f"[SymptomNormalize] 加载标准症状失败: {exc}")

    def build_vocabulary_and_idf(self) -> None:
        vocab_set: set[str] = set()
        doc_freq: dict[str, int] = {}

        for symptom in self.standard_symptoms:
            tf = self.compute_tf(symptom)
            self.tfidf_cache[symptom] = tf
            for word in tf:
                vocab_set.add(word)
                doc_freq[word] = doc_freq.get(word, 0) + 1

        self.vocabulary = list(vocab_set)
        total_docs = max(len(self.standard_symptoms), 1)
        self.idf_map = {
            word: math.log(total_docs / (freq + 1)) + 1 for word, freq in doc_freq.items()
        }


_symptom_normalize: SymptomNormalize | None = None


def get_symptom_normalize() -> SymptomNormalize:
    global _symptom_normalize
    if _symptom_normalize is None:
        _symptom_normalize = SymptomNormalize()
    return _symptom_normalize
