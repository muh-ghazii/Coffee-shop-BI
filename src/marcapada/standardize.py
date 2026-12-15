"""Standardisasi data POS Marcapada terhadap master data (aturan TR-09 dan TR-10).

TR-10  pemetaan store_id POS -> kode cabang Marcapada (master cabang Kalimantan Selatan).
TR-09  standardisasi harga Rupiah: harga satuan dari POS dibulatkan ke kelipatan
       IDR_ROUNDING (Rp100) dan disimpan sebagai bilangan bulat Rupiah.
Nilai asli dari POS tetap tersimpan di bronze (immutable) dan kolom unit_price_src.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import get_settings

# store_id di sistem POS -> kode cabang Marcapada
STORE_CODE_BY_SRC = {1: "BJM", 2: "BJB", 3: "KTB"}

STORE_MASTER_DEFAULT = [
    # store_id_src, store_code, store_name, city, lat, lon, source_location (lokasi di POS)
    (1, "MCP-BJM", "Marcapada Banjarmasin", "Banjarmasin", -3.31987, 114.59075, "Banjarmasin"),
    (2, "MCP-BJB", "Marcapada Banjarbaru", "Banjarbaru", -3.44060, 114.83650, "Banjarbaru"),
    (3, "MCP-KTB", "Marcapada Kotabaru", "Kotabaru", -3.24267, 116.22514, "Kotabaru"),
]

PRODUCT_GROUP = {
    "Coffee": "Minuman", "Tea": "Minuman", "Drinking Chocolate": "Minuman",
    "Bakery": "Makanan", "Flavours": "Add-on",
    "Coffee beans": "Ritel", "Loose Tea": "Ritel", "Packaged Chocolate": "Ritel", "Branded": "Ritel",
}


def to_idr(unit_price: pd.Series) -> pd.Series:
    """Bulatkan harga Rupiah dari POS ke kelipatan IDR_ROUNDING dan simpan sebagai int64."""
    r = get_settings().idr_rounding
    return (np.round(unit_price.astype(float) / r) * r).astype("int64")


def product_size(detail: pd.Series) -> pd.Series:
    """Ambil ukuran dari akhiran nama produk (Sm/Rg/Lg); selain itu None."""
    ext = detail.str.extract(r"\b(Sm|Rg|Lg)$", expand=False)
    return ext.where(ext.notna(), None)
