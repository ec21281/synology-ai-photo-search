import logging
from typing import Optional

logger = logging.getLogger(__name__)

KR_ADMIN1_MAP = {
    "Seoul": "서울특별시",
    "Busan": "부산광역시",
    "Daegu": "대구광역시",
    "Incheon": "인천광역시",
    "Gwangju": "광주광역시",
    "Daejeon": "대전광역시",
    "Ulsan": "울산광역시",
    "Sejong": "세종특별자치시",
    "Sejong-si": "세종특별자치시",
    "Gyeonggi-do": "경기도",
    "Gangwon-do": "강원특별자치도",
    "North Chungcheong": "충청북도",
    "Chungcheongbuk-do": "충청북도",
    "South Chungcheong": "충청남도",
    "Chungcheongnam-do": "충청남도",
    "North Jeolla": "전북특별자치도",
    "Jeollabuk-do": "전북특별자치도",
    "South Jeolla": "전라남도",
    "Jeollanam-do": "전라남도",
    "North Gyeongsang": "경상북도",
    "Gyeongsangbuk-do": "경상북도",
    "South Gyeongsang": "경상남도",
    "Gyeongsangnam-do": "경상남도",
    "Jeju": "제주특별자치도",
    "Jeju-do": "제주특별자치도",
}

COUNTRY_KO_MAP = {
    "KR": "대한민국",
    "JP": "일본",
    "US": "미국",
    "CN": "중국",
    "TW": "대만",
    "HK": "홍콩",
    "VN": "베트남",
    "TH": "태국",
    "SG": "싱가포르",
    "FR": "프랑스",
    "IT": "이탈리아",
    "CH": "스위스",
    "DE": "독일",
    "GB": "영국",
    "ES": "스페인",
    "AU": "호주",
    "CA": "캐나다",
}


def reverse_geocode_offline(lat: Optional[float], lon: Optional[float]) -> Optional[str]:
    """Converts (lat, lon) to a human-readable location tag completely offline."""
    if lat is None or lon is None:
        return None
    try:
        import reverse_geocoder as rg

        results = rg.search([(float(lat), float(lon))], mode=1)
        if not results:
            return None
        r = results[0]
        cc = str(r.get("cc") or "").upper()
        admin1 = str(r.get("admin1") or "").strip()
        name = str(r.get("name") or "").strip()

        if cc == "KR":
            ko_admin1 = KR_ADMIN1_MAP.get(admin1, admin1)
            parts = [p for p in [ko_admin1, name] if p]
            if ko_admin1 and admin1 and ko_admin1 != admin1:
                return f"{' '.join(parts)} ({admin1})"
            return " ".join(parts) if parts else "대한민국"

        country_label = COUNTRY_KO_MAP.get(cc, cc)
        parts = [p for p in [country_label, admin1, name] if p]
        return " ".join(parts) if parts else None
    except Exception as exc:
        logger.debug("Offline reverse geocoding failed for (%s, %s): %s", lat, lon, exc)
        return None
