"""Build and enrich data/issuer_taxonomy.json across ICE Clear Credit & DTCC CDS issuers.

Uses:
1. Curated Core AI & 2-tier credit sub-sector rules (scripts/issuer_taxonomy.py)
2. Free SEC EDGAR SIC enrichment (company_tickers.json + submissions JSON, cached under cache/sec_edgar/)
3. Curated non-US / LBO / private 144A FinCo mappings where SIC is unavailable

Usage:
    python scripts/enrich_issuer_taxonomy.py
    python scripts/enrich_issuer_taxonomy.py --offline
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any

import pandas as pd
import requests

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_data as bd  # noqa: E402
import issuer_taxonomy as itax  # noqa: E402

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSION_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
SEC_USER_AGENT = "DTCC-CDS-Tracker/1.0 (https://github.com/kawaskijt/DTCC_CDS; research-dashboard@users.noreply.github.com)"

# Explicit curated overrides for entities whose names are ambiguous, abbreviations, private LBOs,
# or non-US issuers without direct SEC EDGAR SIC filings.
CURATED_ENTITIES: dict[str, dict[str, Any]] = {
    # Core AI / Tech / Semiconductors / Hardware
    "XEROX": {"sub": "office_print", "rec": 0.20, "sic": 3577},
    "BROADCOM": {"sub": "semiconductors"},
    "ARROW ELECTRONICS": {"sub": "it_hardware_ems"},
    "AVNET": {"sub": "it_hardware_ems"},
    "ADVANCED MICRO DEVICES": {"sub": "semiconductors"},
    "INTERNATIONAL BUSINESS MACHINES": {"sub": "ai_infra"},
    "DXC TECHNOLOGY": {"sub": "fintech_it_services"},
    "CONDUENT": {"sub": "fintech_it_services"},
    "CLOUD SOFTWARE": {"sub": "enterprise_software", "rec": 0.20},
    "TIBCO SOFTWARE": {"sub": "enterprise_software", "rec": 0.20},
    "CITRIX": {"sub": "enterprise_software", "rec": 0.20},
    "ION PLATFORM": {"sub": "enterprise_software"},
    "BARRACUDA NETWORKS": {"sub": "enterprise_software"},
    "CA": {"sub": "enterprise_software"},
    "FISERV": {"sub": "fintech_it_services"},
    "FIRST DATA": {"sub": "fintech_it_services"},
    "WORLDLINE": {"sub": "fintech_it_services"},
    "NEXI": {"sub": "fintech_it_services"},
    "ATOS": {"sub": "fintech_it_services", "rec": 0.15},
    "HP": {"sub": "it_hardware_ems"},
    "HEWLETT PACKARD": {"sub": "it_hardware_ems"},
    "HEWLETT PACKARD ENTERPRISE": {"sub": "ai_infra"},
    "HONEYWELL": {"sub": "aerospace_defense"},
    "HITACHI": {"sub": "capital_goods_machinery"},
    "FUJITSU": {"sub": "it_hardware_ems"},
    "PANASONIC": {"sub": "it_hardware_ems"},
    "NEC": {"sub": "it_hardware_ems"},
    "ERICSSON": {"sub": "it_hardware_ems"},
    "TELEFONAKTIEBOLAGET L M ERICSSON": {"sub": "it_hardware_ems"},
    "TELEFONAKTIEBOLAGET LM ERICSSON": {"sub": "it_hardware_ems"},
    "NOKIA": {"sub": "it_hardware_ems"},
    "UNISYS": {"sub": "fintech_it_services"},
    "JABIL": {"sub": "it_hardware_ems"},
    "SANMINA": {"sub": "it_hardware_ems"},
    "FLEX": {"sub": "it_hardware_ems"},
    "SOFTBANK": {"sub": "ai_infra"},
    "BILIBILI": {"sub": "media_entertainment_ads"},
    "SPRINT": {"sub": "telecom_wireless_incumbent"},
    "ZURICH INSURANCE": {"sub": "insurance"},
    "SOLARIS": {"sub": "energy_integrated_ep"},

    # Telecom, Cable, Satellite & Media
    "AT&T": {"sub": "telecom_wireless_incumbent"},
    "ALTICE FINCO": {"sub": "cable_satellite_wireline", "rec": 0.15},
    "ALTICE FRANCE": {"sub": "cable_satellite_wireline", "rec": 0.15},
    "SFR": {"sub": "cable_satellite_wireline", "rec": 0.15},
    "CSC": {"sub": "cable_satellite_wireline", "rec": 0.15},
    "CSC HOLDINGS": {"sub": "cable_satellite_wireline", "rec": 0.15},
    "CCO": {"sub": "cable_satellite_wireline"},
    "CCO HOLDINGS": {"sub": "cable_satellite_wireline"},
    "CHARTER COMMUNICATIONS": {"sub": "cable_satellite_wireline"},
    "DISH NETWORK": {"sub": "cable_satellite_wireline", "rec": 0.20},
    "DISH DBS": {"sub": "cable_satellite_wireline", "rec": 0.20},
    "ECHOSTAR": {"sub": "cable_satellite_wireline", "rec": 0.20},
    "LUMEN TECHNOLOGIES": {"sub": "cable_satellite_wireline", "rec": 0.20},
    "CENTURYLINK": {"sub": "cable_satellite_wireline", "rec": 0.20},
    "FRONTIER COMMUNICATIONS": {"sub": "cable_satellite_wireline", "rec": 0.20},
    "WINDSTREAM": {"sub": "cable_satellite_wireline", "rec": 0.20},
    "RADIATE HOLDCO": {"sub": "cable_satellite_wireline", "rec": 0.20},
    "IHEARTCOMMUNICATIONS": {"sub": "media_entertainment_ads", "rec": 0.15},
    "CLEAR CHANNEL OUTDOOR": {"sub": "media_entertainment_ads", "rec": 0.18},
    "CUMULUS MEDIA": {"sub": "media_entertainment_ads", "rec": 0.15},
    "SINCLAIR BROADCAST": {"sub": "media_entertainment_ads", "rec": 0.15},
    "AMC ENTERTAINMENT": {"sub": "media_entertainment_ads", "rec": 0.15},
    "CABLE WIRELESS": {"sub": "cable_satellite_wireline"},
    "ALCATEL LUCENT": {"sub": "it_hardware_ems"},
    "BOUYGUES": {"sub": "telecom_wireless_incumbent"},
    "FIBERCOP": {"sub": "telecom_wireless_incumbent"},
    "SUNRISE": {"sub": "telecom_wireless_incumbent"},
    "UNITED": {"sub": "cable_satellite_wireline"},
    "DEUTSCHE TELEKOM": {"sub": "telecom_wireless_incumbent"},
    "ORANGE": {"sub": "telecom_wireless_incumbent"},
    "TELEFONICA": {"sub": "telecom_wireless_incumbent"},
    "TELEKOM AUSTRIA": {"sub": "telecom_wireless_incumbent"},
    "KONINKLIJKE KPN": {"sub": "telecom_wireless_incumbent"},
    "AMERICA MOVIL BURSATIL VARIABLE": {"sub": "telecom_wireless_incumbent"},

    # Financials / Banks / Insurance / Specialty Finance
    "ASSURED GUARANTY": {"sub": "insurance"},
    "ASURION": {"sub": "insurance"},
    "ALLIANZ": {"sub": "insurance"},
    "AXA": {"sub": "insurance"},
    "AEGON": {"sub": "insurance"},
    "AVIVA": {"sub": "insurance"},
    "ASSICURAZIONI GENERALI": {"sub": "insurance"},
    "GENERALI": {"sub": "insurance"},
    "LEGAL AND GENERAL": {"sub": "insurance"},
    "MUNICH RE": {"sub": "insurance"},
    "MUENCHENER RUECKVERSICHERUNGS": {"sub": "insurance"},
    "HANNOVER RUECK": {"sub": "insurance"},
    "SCOR": {"sub": "insurance"},
    "SWISS RE": {"sub": "insurance"},
    "NN": {"sub": "insurance"},
    "AMWINS": {"sub": "insurance"},
    "ALLY FINANCIAL": {"sub": "specialty_finance_alt_am"},
    "AMERICAN EXPRESS": {"sub": "specialty_finance_alt_am"},
    "CAPITAL ONE FINANCIAL": {"sub": "specialty_finance_alt_am"},
    "BLOCK FINANCIAL": {"sub": "fintech_it_services"},
    "INTRUM": {"sub": "specialty_finance_alt_am", "rec": 0.20},
    "DEUTSCHE BANK": {"sub": "banks_brokers"},
    "CREDIT AGRICOLE": {"sub": "banks_brokers"},
    "BANK OF AMERICA": {"sub": "banks_brokers"},
    "BANK OF SCOTLAND": {"sub": "banks_brokers"},
    "BANK OF CHINA": {"sub": "banks_brokers"},
    "BANK PHILIPPINE IS": {"sub": "banks_brokers"},
    "BANCO BPM": {"sub": "banks_brokers"},
    "BANCO BILBAO VIZCAYA ARGENTARIA": {"sub": "banks_brokers"},
    "AUSTRALIA AND NEW ZEALAND BANKING": {"sub": "banks_brokers"},
    "COMMONWEALTH BANK AUSTRALIA": {"sub": "banks_brokers"},
    "CANADIAN IMPERIAL BANK": {"sub": "banks_brokers"},
    "CHINA DEVELOPMENT BANK": {"sub": "banks_brokers"},
    "EXPORT IMPORT BANK": {"sub": "banks_brokers"},
    "EXPORT IMPORT BANK KOREA": {"sub": "banks_brokers"},
    "EXPORT IMPORT BANK OF CHINA": {"sub": "banks_brokers"},
    "CITIZENS FINANCIAL": {"sub": "banks_brokers"},
    "GOLDMAN SACHS": {"sub": "banks_brokers"},
    "JPMORGAN CHASE": {"sub": "banks_brokers"},
    "MORGAN STANLEY": {"sub": "banks_brokers"},
    "WELLS FARGO": {"sub": "banks_brokers"},

    # Healthcare & Pharma
    "AETNA": {"sub": "healthcare_providers_plans"},
    "BRISTOL MYERS SQUIBB": {"sub": "pharma_biotech"},
    "COMMUNITY HEALTH SYSTEMS": {"sub": "healthcare_providers_plans", "rec": 0.18},
    "BAUSCH HEALTH": {"sub": "pharma_biotech", "rec": 0.18},
    "NIDDA HEALTHCARE": {"sub": "pharma_biotech"},
    "STADA": {"sub": "pharma_biotech"},

    # Retail, Consumer, Food/Bev & Apparel
    "ANHEUSER BUSCH INBEV": {"sub": "consumer_staples_food_bev"},
    "COCA COLA": {"sub": "consumer_staples_food_bev"},
    "BRITISH AMERICAN TOBACCO": {"sub": "consumer_staples_food_bev"},
    "ALTADIS": {"sub": "consumer_staples_food_bev"},
    "ARCHER DANIELS MIDLAND": {"sub": "consumer_staples_food_bev"},
    "BOPARAN": {"sub": "consumer_staples_food_bev"},
    "BELLIS ACQUISITION": {"sub": "consumer_staples_food_bev"},
    "CARREFOUR": {"sub": "consumer_staples_food_bev"},
    "BATH AND BODY WORKS": {"sub": "specialty_dept_retail"},
    "CAMPBELL SOUP": {"sub": "consumer_staples_food_bev"},
    "COX COMMUNICATIONS": {"sub": "cable_satellite_wireline"},
    "EDP": {"sub": "utilities_regulated"},
    "EG GLOBAL": {"sub": "specialty_dept_retail"},
    "EIDP": {"sub": "chemicals"},
    "ELO": {"sub": "consumer_staples_food_bev"},
    "ERP OPERATING LIMITED PARTNERSHIP": {"sub": "reit_property"},
    "ERP OPERATING LTD PARTNERSHIP": {"sub": "reit_property"},
    "ERP OPER LTD PSHIP": {"sub": "reit_property"},
    "ERP OPERATING": {"sub": "reit_property"},
    "ESSENDI": {"sub": "lodging_gaming_leisure"},
    "EDISON": {"sub": "utilities_regulated"},
    "ELI": {"sub": "pharma_biotech"},
    "ENBW ENERGIE BADEN WUERTTEMBERG": {"sub": "utilities_regulated"},
    "ENERGY TRANSFER": {"sub": "energy_midstream"},
    "FREEPORT MCMORAN": {"sub": "metals_mining"},
    "GATX": {"sub": "transport_logistics"},
    "GKN": {"sub": "aerospace_defense"},
    "GENERAL MILLS": {"sub": "consumer_staples_food_bev"},
    "HAPAG LLOYD": {"sub": "transport_logistics"},
    "HEALTHPEAK OP": {"sub": "reit_property"},
    "HILLSHIRE BRANDS": {"sub": "consumer_staples_food_bev"},
    "HOCHTIEF": {"sub": "building_materials"},
    "HUTCHISON WHAMPOA": {"sub": "capital_goods_machinery"},
    "ICELAND": {"sub": "consumer_staples_food_bev"},
    "INTERNATIONAL LEASE": {"sub": "specialty_finance_alt_am"},
    "INTERNATIONAL BUSINESS MACHINES": {"sub": "ai_infra"},
    "IRON MOUNTAIN": {"sub": "datacenter"},
    "JOHNSON CONTROLS INTERNATIONAL PUBLIC": {"sub": "capital_goods_machinery"},
    "JTI": {"sub": "consumer_staples_food_bev"},
    "JEFFERIES FINANCIAL": {"sub": "banks_brokers"},
    "K+S": {"sub": "chemicals"},
    "LA PACIFIC": {"sub": "building_materials"},
    "LADBROKES CORAL": {"sub": "lodging_gaming_leisure"},
    "LAIR LIQUIDE SA POUR LETUDE ET LEXPLOITATION DES PROCEDES GEORGES CLAUDE": {"sub": "chemicals"},
    "LOXAM": {"sub": "capital_goods_machinery"},
    "LAGARDERE": {"sub": "media_entertainment_ads"},
    "LINCOLN NATIONAL": {"sub": "insurance"},
    "LIONPOLARIS LUX": {"sub": "consumer_staples_food_bev"},
    "MG": {"sub": "insurance"},
    "MODULAIRE GLOBAL": {"sub": "capital_goods_machinery"},
    "MPT OPERATING": {"sub": "reit_property"},
    "MCDONALDS": {"sub": "lodging_gaming_leisure"},
    "MERCEDES BENZ": {"sub": "auto_oems"},
    "MERITOR": {"sub": "auto_parts_mobility"},
    "METSA BOARD": {"sub": "packaging_paper"},
    "MONITCHEM HOLDCO 3": {"sub": "chemicals"},
    "NOVAFIVES": {"sub": "capital_goods_machinery"},
    "NXP": {"sub": "semiconductors"},
    "NATIONAL GRID": {"sub": "utilities_regulated"},
    "NEW IMMO": {"sub": "reit_property"},
    "NORFOLK SOUTHERN": {"sub": "transport_logistics"},
    "OAKEAGLE ACQUIRECO": {"sub": "consumer_staples_food_bev"},
    "ORIGIN ENERGY": {"sub": "utilities_regulated"},
    "OLYMPUS WATER": {"sub": "chemicals"},
    "OWENS IL": {"sub": "packaging_paper"},
    "PT PERTAMINA PERSERO": {"sub": "energy_integrated_ep"},
    "PETROLIAM NASIONAL BHD PETRONAS": {"sub": "energy_integrated_ep"},
    "POST": {"sub": "consumer_staples_food_bev"},
    "PROGRESS ENERGY": {"sub": "utilities_regulated"},
    "ROCKET COMPANIES": {"sub": "specialty_finance_alt_am"},
    "ROLLS ROYCE": {"sub": "aerospace_defense"},
    "RELIANCE INDUSTRIES": {"sub": "energy_integrated_ep"},
    "REYNOLDS AMERICAN": {"sub": "consumer_staples_food_bev"},
    "SAFEWAY": {"sub": "consumer_staples_food_bev"},
    "SCENTRE MANAGEMENT LTD AS RESPONSIBLE ENTITY OF SCENTRE GROUP TR 1": {"sub": "reit_property"},
    "SEKISUI HOUSE": {"sub": "homebuilders_re_svcs"},
    "SKY": {"sub": "media_entertainment_ads"},
    "STANDARD BUILDING SOLUTIONS": {"sub": "building_materials"},
    "SUPERVALU": {"sub": "consumer_staples_food_bev"},
    "SAFEHOLD": {"sub": "reit_property"},
    "SAMHALLSBYGGNADSBOLAGET I NORDEN": {"sub": "reit_property"},
    "SOUTHERN CROSS AIRPORTS CORP PTY": {"sub": "transport_logistics"},
    "SOUTHERN": {"sub": "utilities_regulated"},
    "SUN HUNG KAI PROPERTIES": {"sub": "reit_property"},
    "SUNTORY GLOBAL SPIRITS": {"sub": "consumer_staples_food_bev"},
    "SVENSKA CELLULOSA AB SCA": {"sub": "packaging_paper"},
    "SWEDISH MATCH": {"sub": "consumer_staples_food_bev"},
    "SWIRE PACIFIC": {"sub": "capital_goods_machinery"},
    "SWISS REINSURANCE": {"sub": "insurance"},
    "TDC": {"sub": "telecom_wireless_incumbent"},
    "TK ELEVATOR": {"sub": "capital_goods_machinery"},
    "TRANSURBAN": {"sub": "transport_logistics"},
    "TWDC ENTERPRISES 18": {"sub": "media_entertainment_ads"},
    "TATE AND LYLE": {"sub": "consumer_staples_food_bev"},
    "TELSTRA": {"sub": "telecom_wireless_incumbent"},
    "TOLL BROTHERS": {"sub": "homebuilders_re_svcs"},
    "UNIBAIL RODAMCO WESTFIELD": {"sub": "reit_property"},
    "UNITED RENTS NORTH AMERICA": {"sub": "capital_goods_machinery"},
    "UNION PACIFIC": {"sub": "transport_logistics"},
    "UNITED": {"sub": "cable_satellite_wireline"},
    "MEXICO": {"sub": "sovereign_em"},
    "UNITED PARCEL SERVICE": {"sub": "transport_logistics"},
    "UNITED STATES STEEL": {"sub": "metals_mining"},
    "VF": {"sub": "apparel_consumer_products"},
    "VICI NT": {"sub": "reit_property"},
    "VICI PROPERTIES": {"sub": "reit_property"},
    "VATTENFALL": {"sub": "utilities_regulated"},
    "VERISURE MIDHOLDING": {"sub": "business_services"},
    "VISTANCE NETWORKS": {"sub": "telecom_wireless_incumbent"},
    "WENDEL": {"sub": "specialty_finance_alt_am"},
    "WILLIAMS COMPANIES": {"sub": "energy_midstream"},
    "XLIT": {"sub": "insurance"},
    "XPLR INFRASTRUCTURE OPERATING PARTNERS": {"sub": "utilities_regulated"},
    "XSTRATA": {"sub": "metals_mining"},
    "ZEGONA": {"sub": "telecom_wireless_incumbent"},
    "AUTOZONE": {"sub": "specialty_dept_retail"},
    "DILLARDS": {"sub": "specialty_dept_retail"},
    "STAPLES": {"sub": "specialty_dept_retail", "rec": 0.18},
    "OFFICE DEPOT": {"sub": "specialty_dept_retail", "rec": 0.18},
    "CECONOMY": {"sub": "specialty_dept_retail"},
    "DUFRY ONE": {"sub": "specialty_dept_retail"},
    "AVOLTA": {"sub": "specialty_dept_retail"},
    "BRUNSWICK": {"sub": "apparel_consumer_products"},
    "BLACK AND DECKER": {"sub": "apparel_consumer_products"},
    "DE": {"sub": "apparel_consumer_products"},

    # Airlines, Travel, Gaming, Lodging
    "AMERICAN AIRLINES": {"sub": "airlines"},
    "BRITISH AIRWAYS": {"sub": "airlines"},
    "AIR FRANCE KLM": {"sub": "airlines"},
    "SPIRIT AIRLINES": {"sub": "airlines", "rec": 0.15},
    "BRIGHTSTAR LOTTERY": {"sub": "lodging_gaming_leisure"},
    "CIRSA": {"sub": "lodging_gaming_leisure"},
    "MOTION FINCO": {"sub": "lodging_gaming_leisure"},
    "MOTION BONDCO": {"sub": "lodging_gaming_leisure"},

    # Automotive, Auto Parts & Mobility
    "BAYERISCHE MOTOREN WERKE": {"sub": "auto_oems"},
    "AMERICAN AXLE AND MANUFACTURING": {"sub": "auto_parts_mobility"},
    "CONTINENTAL": {"sub": "auto_parts_mobility"},
    "COOPER TIRE AND RUBBER": {"sub": "auto_parts_mobility"},
    "BELRON": {"sub": "auto_parts_mobility"},
    "HERTZ": {"sub": "auto_parts_mobility", "rec": 0.15},
    "CARVANA": {"sub": "auto_parts_mobility", "rec": 0.20},

    # Energy, Power & Utilities
    "AMERICAN ELECTRIC POWER": {"sub": "utilities_regulated"},
    "AUSGRID OPERATOR": {"sub": "utilities_regulated"},
    "ELECTRICITE DE FRANCE": {"sub": "utilities_regulated"},
    "CANADIAN NATURAL RESOURCES": {"sub": "energy_integrated_ep"},
    "CRESCENT ENERGY": {"sub": "energy_integrated_ep"},
    "DEVON ENERGY": {"sub": "energy_integrated_ep"},
    "APA": {"sub": "energy_integrated_ep"},

    # Real Estate & Homebuilders
    "AMERICAN TOWER": {"sub": "reit_property"},
    "BOSTON PROPERTIES": {"sub": "reit_property"},
    "DR HORTON": {"sub": "homebuilders_re_svcs"},
    "ANYWHERE REAL ESTATE": {"sub": "homebuilders_re_svcs"},
    "BUILDERS FIRSTSOURCE": {"sub": "building_materials"},

    # Materials, Metals, Chemicals & Packaging
    "ANGLO AMERICAN": {"sub": "metals_mining"},
    "CLEVELAND CLIFFS": {"sub": "metals_mining"},
    "CONSTELLIUM": {"sub": "metals_mining"},
    "CROWN EURO": {"sub": "packaging_paper"},
    "ARDAGH": {"sub": "packaging_paper", "rec": 0.18},
    "DSM": {"sub": "chemicals"},
    "COMPAGNIE DE SAINT GOBAIN": {"sub": "building_materials"},
    "HEIDELBERG MATERIALS": {"sub": "building_materials"},
    "CIMIC": {"sub": "building_materials"},

    # Industrials, Aerospace, Transport & Business Services
    "BAE SYSTEMS": {"sub": "aerospace_defense"},
    "CNH INDUSTRIAL": {"sub": "capital_goods_machinery"},
    "ALBION FINANCING 1": {"sub": "capital_goods_machinery"},
    "BCR BRISA CONCESSAO RODOVIARIA": {"sub": "transport_logistics"},
    "AIRPORT AUTHORITY": {"sub": "transport_logistics"},
    "COMPASS": {"sub": "business_services"},
    "ADT": {"sub": "business_services"},

    # Sovereigns (explicitly verify DM vs EM)
    "ARGENTINE REPUBLIC": {"sub": "sovereign_em"},
    "ARAB REPUBLIC EGYPT": {"sub": "sovereign_em"},
    "DOMINICAN REPUBLIC": {"sub": "sovereign_em"},
    "DUBAI GOVERNMENT": {"sub": "sovereign_em"},
    "EMIRATE OF ABU DHABI": {"sub": "sovereign_em"},
    "FEDERAL REPUBLIC NIGERIA": {"sub": "sovereign_em"},
    "FEDERATIVE REPUBLIC BRAZIL": {"sub": "sovereign_em"},
    "REPUBLIC COLOMBIA": {"sub": "sovereign_em"},
    "REPUBLIC COSTA RICA": {"sub": "sovereign_em"},
    "REPUBLIC EL SALVADOR": {"sub": "sovereign_em"},
    "REPUBLIC GUATEMALA": {"sub": "sovereign_em"},
    "REPUBLIC PERU": {"sub": "sovereign_em"},
    "REPUBLIC SOUTH AFRICA": {"sub": "sovereign_em"},
    "REPUBLIC TURKEY": {"sub": "sovereign_em"},
    "REPUBLIC OF ANGOLA": {"sub": "sovereign_em"},
    "REPUBLIC OF ECUADOR": {"sub": "sovereign_em"},
    "REPUBLIC OF KENYA": {"sub": "sovereign_em"},
    "ORIENTAL REPUBLIC URUGUAY": {"sub": "sovereign_em"},
    "KINGDOM MOROCCO": {"sub": "sovereign_em"},
    "HUNGARY": {"sub": "sovereign_em"},
    "SAUDI ARABIA": {"sub": "sovereign_em"},
    "COMMONWEALTH AUSTRALIA": {"sub": "sovereign_dm"},
    "FEDERAL REPUBLIC GERMANY": {"sub": "sovereign_dm"},
    "FRENCH REPUBLIC": {"sub": "sovereign_dm"},
    "KINGDOM BELGIUM": {"sub": "sovereign_dm"},
    "KINGDOM SPAIN": {"sub": "sovereign_dm"},
    "REPUBLIC AUSTRIA": {"sub": "sovereign_dm"},
    "REPUBLIC FINLAND": {"sub": "sovereign_dm"},
    "REPUBLIC IRELAND": {"sub": "sovereign_dm"},
    "REPUBLIC ITALY": {"sub": "sovereign_dm"},
    "REPUBLIC PORTUGAL": {"sub": "sovereign_dm"},
    "UNITED KINGDOM": {"sub": "sovereign_dm"},
    "UNITED STATES OF AMERICA": {"sub": "sovereign_dm"},
    "KINGDOM OF THE NETHERLANDS": {"sub": "sovereign_dm"},
    "REPUBLIC OF GHANA": {"sub": "sovereign_em"},
    "REPUBLIC OF KAZAKHSTAN": {"sub": "sovereign_em"},
    "REPUBLIC OF INDIA": {"sub": "sovereign_em"},
    "HELLENIC REPUBLIC": {"sub": "sovereign_dm"},
    "SULTANATE OF OMAN": {"sub": "sovereign_em"},
    "KINGDOM OF BAHRAIN": {"sub": "sovereign_em"},
    "KINGDOM OF THAILAND": {"sub": "sovereign_em"},
    "STATE OF ISRAEL": {"sub": "sovereign_em"},
    "REPUBLIC OF KOREA": {"sub": "sovereign_dm"},
    "REPUBLIC OF THE PHILIPPINES": {"sub": "sovereign_em"},
    "REPUBLIC OF INDONESIA": {"sub": "sovereign_em"},
    "REPUBLIC OF CHILE": {"sub": "sovereign_em"},
    "REPUBLIC OF COTE D IVOIRE": {"sub": "sovereign_em"},
    "JAPAN": {"sub": "sovereign_dm"},
    "MALAYSIA": {"sub": "sovereign_em"},
    "CHINA": {"sub": "sovereign_em"},

    # Additional curated corporate entities from DTCC/ICE audit
    "ELIS": {"sub": "business_services"},
    "WEBUILD": {"sub": "building_materials"},
    "SHIMIZU": {"sub": "building_materials"},
    "I M A INDUSTRIA MACCHINE AUTOMATICHE": {"sub": "capital_goods_machinery"},
    "MITSUBISHI": {"sub": "capital_goods_machinery"},
    "MITSUI": {"sub": "capital_goods_machinery"},
    "MARUBENI": {"sub": "capital_goods_machinery"},
    "ITOCHU": {"sub": "capital_goods_machinery"},
    "SUMITOMO": {"sub": "capital_goods_machinery"},
    "ORIX": {"sub": "specialty_finance_alt_am"},
    "NIPPON YUSEN KABUSHIKI KAISHA": {"sub": "transport_logistics"},
    "MITSUI O S K LINES": {"sub": "transport_logistics"},
    "KAWASAKI KISEN KAISHA": {"sub": "transport_logistics"},
    "KINTETSU": {"sub": "transport_logistics"},
    "ROTHESAY LIFE": {"sub": "insurance"},
    "ACRISURE": {"sub": "insurance"},
    "ASSETMARK FINANCIAL": {"sub": "specialty_finance_alt_am"},
    "CAISSE FRANCAISE DE FINANCEMENT LOCAL": {"sub": "banks_brokers"},
    "APOLLO DEBT SOLUTIONS BDC": {"sub": "specialty_finance_alt_am"},
    "L CATTERTON MANAGEMENT": {"sub": "specialty_finance_alt_am"},
    "PRETIUM PARTNERS": {"sub": "specialty_finance_alt_am"},
    "GRANT THORNTON ADVISORS": {"sub": "business_services"},
    "JERROLD FINCO": {"sub": "specialty_finance_alt_am"},
    "SHERWOOD FINANCING": {"sub": "specialty_finance_alt_am"},
    "CROWN EUROPEAN": {"sub": "packaging_paper"},
    "MULTI COLOR": {"sub": "packaging_paper"},
    "SYNTHOMER": {"sub": "chemicals"},
    "LENZING": {"sub": "chemicals"},
    "LD CELULOSE": {"sub": "packaging_paper"},
    "FMG RESOURCES": {"sub": "metals_mining"},
    "AMERICAN WELDING AND GAS": {"sub": "chemicals"},
    "CHEPLAPHARM ARZNEIMITTEL": {"sub": "pharma_biotech"},
    "CARESTREAM HEALTH": {"sub": "medtech_lifesci"},
    "HANGER": {"sub": "healthcare_providers_plans"},
    "MEDICAL SOLUTIONS": {"sub": "healthcare_providers_plans"},
    "ALVOTECH": {"sub": "pharma_biotech"},
    "MPH ACQUISITION": {"sub": "healthcare_providers_plans"},
    "TEAMSYSTEM": {"sub": "enterprise_software"},
    "SMARTSHEET": {"sub": "enterprise_software"},
    "PROOFPOINT": {"sub": "enterprise_software"},
    "SOPHOS": {"sub": "enterprise_software"},
    "CCC INTELLIGENT SOLUTIONS": {"sub": "enterprise_software"},
    "VERIFONE SYSTEMS": {"sub": "fintech_it_services"},
    "GRAB": {"sub": "fintech_it_services"},
    "BECHTLE": {"sub": "fintech_it_services"},
    "MAGENTA BUYER": {"sub": "enterprise_software"},
    "TELEGRAM": {"sub": "media_entertainment_ads"},
    "TDF INFRASTRUCTURE": {"sub": "telecom_wireless_incumbent"},
    "VZ SECURED FINANCING": {"sub": "cable_satellite_wireline"},
    "GOGO INTERMEDIATE": {"sub": "telecom_wireless_incumbent"},
    "SINCLAIR TELEVISION": {"sub": "media_entertainment_ads"},
    "FUTURE": {"sub": "media_entertainment_ads"},
    "CHOBANI": {"sub": "consumer_staples_food_bev"},
    "WHITBREAD": {"sub": "lodging_gaming_leisure"},
    "STONEGATE PUB": {"sub": "lodging_gaming_leisure"},
    "888 ACQUISITIONS": {"sub": "lodging_gaming_leisure"},
    "TVL FINANCE": {"sub": "lodging_gaming_leisure"},
    "SANDS CHINA": {"sub": "lodging_gaming_leisure"},
    "RLJ LODGING TRUST": {"sub": "reit_property"},
    "VIVION INVESTMENTS": {"sub": "reit_property"},
    "CORELOGIC": {"sub": "reit_property"},
    "SHEA HOMES": {"sub": "homebuilders_re_svcs"},
    "FIBRA SOMA": {"sub": "reit_property"},
    "THE VERY": {"sub": "specialty_dept_retail"},
    "MAXEDA DIY": {"sub": "specialty_dept_retail"},
    "LOVES TRAVEL STOPS": {"sub": "specialty_dept_retail"},
    "MULTIVERSITY": {"sub": "business_services"},
    "MARB BONDCO": {"sub": "consumer_staples_food_bev"},
    "ADLER PELZER": {"sub": "auto_parts_mobility"},
    "ASBURY AUTOMOTIVE": {"sub": "auto_parts_mobility"},
    "ASBURY AUTO": {"sub": "auto_parts_mobility"},
    "RUMBLEON": {"sub": "auto_parts_mobility"},
    "SK ON": {"sub": "auto_parts_mobility"},
    "ALTEC INDUSTRIES": {"sub": "capital_goods_machinery"},
    "MERCURY SYSTEMS": {"sub": "aerospace_defense"},
    "PERATON": {"sub": "aerospace_defense"},
    "ACOSTA": {"sub": "business_services"},
    "THE PAPE": {"sub": "capital_goods_machinery"},
    "EVOCA": {"sub": "capital_goods_machinery"},
    "MOBICO": {"sub": "transport_logistics"},
    "CPV SHORE": {"sub": "utilities_regulated"},
}


def _collect_all_issuers() -> tuple[list[str], list[str]]:
    """Return (ice_names, all_clean_names) across ICE snapshots, cds_data.json, and cached CSVs."""
    ice_set: set[str] = set()
    ice_dir = REPO_ROOT / "data" / "ice_settlements"
    if ice_dir.exists():
        for jp in sorted(ice_dir.glob("*.json")):
            try:
                payload = json.loads(jp.read_text(encoding="utf-8"))
                for rec in payload.get("records") or []:
                    nm = str(rec.get("name") or "").strip()
                    if nm:
                        ice_set.add(nm)
            except Exception:
                continue
        for cp in sorted(ice_dir.glob("icc_single_names_*.csv")):
            try:
                df = pd.read_csv(cp, usecols=["name"])
                for nm in df["name"].dropna().astype(str):
                    nm_s = nm.strip()
                    if nm_s:
                        ice_set.add(nm_s)
            except Exception:
                continue

    ice_ref_path = REPO_ROOT / "data" / "ice_reference_entities.json"
    if ice_ref_path.exists():
        try:
            ref_payload = json.loads(ice_ref_path.read_text(encoding="utf-8"))
            for nm in (ref_payload.get("red6") or {}).values():
                nm_s = str(nm or "").strip()
                if nm_s:
                    ice_set.add(nm_s)
        except Exception:
            pass

    all_set: set[str] = set(ice_set)
    cds_json = REPO_ROOT / "site" / "data" / "cds_data.json"
    if cds_json.exists():
        try:
            issuers = json.loads(cds_json.read_text(encoding="utf-8")).get("issuers") or []
            for nm in issuers:
                base = re.sub(r"\s*\(Sub\)\s*$", "", str(nm or ""), flags=re.I).strip()
                cleaned = bd._clean_entity_string(base)
                if cleaned:
                    all_set.add(cleaned)
        except Exception:
            pass

    csv_dir = REPO_ROOT / "cache" / "csvs"
    if csv_dir.exists():
        csvs = sorted(csv_dir.glob("*.csv"))
        if csvs:
            try:
                raw = bd._load_raw_cds_frames(csvs)
                resolved = bd._resolve_issuers_two_pass(raw)
                for nm in resolved["issuer"].dropna().astype(str).unique():
                    base = re.sub(r"\s*\(Sub\)\s*$", "", nm, flags=re.I).strip()
                    cleaned = bd._clean_entity_string(base)
                    if cleaned:
                        all_set.add(cleaned)
            except Exception as exc:
                print(f"[warn] Could not scan cache/csvs: {exc}", file=sys.stderr)

    return sorted(ice_set), sorted(all_set)


def _load_sec_ticker_index(cache_dir: Path, offline: bool = False) -> dict[str, int]:
    """Build normalized company_name -> CIK index from SEC EDGAR company_tickers.json."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    tickers_file = cache_dir / "company_tickers.json"
    if not tickers_file.exists():
        if offline:
            print("[info] SEC company_tickers.json not cached and --offline set; skipping SEC fetch.")
            return {}
        try:
            resp = requests.get(SEC_TICKERS_URL, headers={"User-Agent": SEC_USER_AGENT}, timeout=30)
            resp.raise_for_status()
            tickers_file.write_bytes(resp.content)
        except Exception as exc:
            print(f"[warn] Could not fetch SEC company_tickers.json: {exc}", file=sys.stderr)
            return {}

    raw = json.loads(tickers_file.read_text(encoding="utf-8"))
    by_key: dict[str, int] = {}
    for entry in raw.values():
        title = str(entry.get("title") or "").strip()
        cik = entry.get("cik_str")
        if not title or cik is None:
            continue
        ek = itax.resolve_entity_key(title)
        if ek and ek not in by_key:
            by_key[ek] = int(cik)
    return by_key


def _fetch_sec_sic(cik: int, cache_dir: Path, offline: bool = False) -> tuple[int | None, str | None]:
    """Fetch and cache SEC EDGAR 4-digit SIC code for a CIK."""
    sub_dir = cache_dir / "submissions"
    sub_dir.mkdir(parents=True, exist_ok=True)
    out_file = sub_dir / f"CIK{cik:010d}.json"
    if not out_file.exists():
        if offline:
            return None, None
        url = SEC_SUBMISSION_URL.format(cik=cik)
        try:
            time.sleep(0.12)  # Stay comfortably below SEC's 10 req/s rate limit
            resp = requests.get(url, headers={"User-Agent": SEC_USER_AGENT}, timeout=20)
            if resp.status_code != 200:
                return None, None
            payload = resp.json()
            slim = {
                "cik": cik,
                "name": payload.get("name"),
                "sic": payload.get("sic"),
                "sicDescription": payload.get("sicDescription"),
            }
            out_file.write_text(json.dumps(slim), encoding="utf-8")
        except Exception:
            return None, None

    try:
        data = json.loads(out_file.read_text(encoding="utf-8"))
        sic_raw = data.get("sic")
        sic_int = int(sic_raw) if sic_raw is not None and str(sic_raw).strip().isdigit() else None
        return sic_int, data.get("sicDescription")
    except Exception:
        return None, None


def build_registry(offline: bool = False, max_sec_fetches: int = 120) -> dict[str, Any]:
    cache_dir = REPO_ROOT / "cache" / "sec_edgar"
    ice_names, all_names = _collect_all_issuers()
    print(f"Collected {len(ice_names)} ICE single-name entities, {len(all_names)} total unique clean names.")

    sec_index = _load_sec_ticker_index(cache_dir, offline=offline)
    print(f"SEC EDGAR ticker index: {len(sec_index)} normalized entity keys.")

    unique_eks: dict[str, str] = {}
    for nm in all_names:
        ek = itax.resolve_entity_key(nm)
        if ek and ek not in ("UNKNOWN", "") and ek not in unique_eks:
            unique_eks[ek] = nm

    entities_out: dict[str, dict[str, Any]] = {}
    sec_hits = 0
    sec_fetched = 0

    for ek in sorted(unique_eks.keys()):
        sample_name = unique_eks[ek]
        cur = CURATED_ENTITIES.get(ek)
        sic: int | None = cur.get("sic") if cur else None

        # Check SEC cache or fetch for unmatched / SIC-less corporate entities
        rule_info = itax.classify_by_rules(sample_name)
        need_sic = (
            sic is None
            and ek in sec_index
            and rule_info["subsector_key"] not in ("sovereign_dm", "sovereign_em")
            and (
                rule_info["subsector_key"] == "corporate_other"
                or (cache_dir / "submissions" / f"CIK{sec_index[ek]:010d}.json").exists()
                or sec_fetched < max_sec_fetches
            )
        )
        if need_sic:
            sub_file = cache_dir / "submissions" / f"CIK{sec_index[ek]:010d}.json"
            was_cached = sub_file.exists()
            sic, _desc = _fetch_sec_sic(sec_index[ek], cache_dir, offline=offline)
            if not was_cached and not offline:
                sec_fetched += 1
            if sic is not None:
                sec_hits += 1

        if cur is not None:
            entry: dict[str, Any] = {"sub": cur["sub"], "src": "curated"}
            if cur.get("rec") is not None:
                entry["rec"] = float(cur["rec"])
            elif ek in itax.DEBT_STACK_OVERRIDES:
                entry["rec"] = float(itax.DEBT_STACK_OVERRIDES[ek])
            if sic is not None:
                entry["sic"] = int(sic)
            entities_out[ek] = entry
        elif rule_info["subsector_key"] != "corporate_other":
            entry = {"sub": rule_info["subsector_key"], "src": "rule"}
            if ek in itax.DEBT_STACK_OVERRIDES:
                entry["rec"] = float(itax.DEBT_STACK_OVERRIDES[ek])
            if sic is not None:
                entry["sic"] = int(sic)
            if entry["src"] != "rule" or "rec" in entry or "sic" in entry:
                entities_out[ek] = entry
        elif sic is not None:
            sic_sub = itax.map_sic_to_subsector(sic)
            if sic_sub is not None:
                entry = {"sub": sic_sub, "src": "sec_sic", "sic": int(sic)}
                if ek in itax.DEBT_STACK_OVERRIDES:
                    entry["rec"] = float(itax.DEBT_STACK_OVERRIDES[ek])
                entities_out[ek] = entry

    # Ensure every CURATED_ENTITIES entry is always saved even if not in current local snapshot
    for ek, cur in sorted(CURATED_ENTITIES.items()):
        if ek not in entities_out:
            entry = {"sub": cur["sub"], "src": "curated"}
            if cur.get("rec") is not None:
                entry["rec"] = float(cur["rec"])
            if cur.get("sic") is not None:
                entry["sic"] = int(cur["sic"])
            entities_out[ek] = entry

    registry: dict[str, Any] = {
        "version": 1,
        "themes": itax.MACRO_THEMES,
        "subsectors": itax.SUBSECTOR_DEFS,
        "debt_stack_overrides": itax.DEBT_STACK_OVERRIDES,
        "entities": dict(sorted(entities_out.items())),
    }

    # Coverage report
    ice_counts = Counter()
    ice_other: list[str] = []
    for nm in ice_names:
        info = itax.classify_issuer(nm, registry=registry)
        ice_counts[info["subsector_key"]] += 1
        if info["subsector_key"] == "corporate_other":
            ice_other.append(nm)

    all_counts = Counter()
    all_other: list[str] = []
    for nm in all_names:
        info = itax.classify_issuer(nm, registry=registry)
        all_counts[info["subsector_key"]] += 1
        if info["subsector_key"] == "corporate_other":
            all_other.append(nm)

    print(f"Registry entities saved: {len(entities_out)} (SEC SIC attached: {sec_hits}, newly fetched: {sec_fetched})")
    ice_other_pct = (100.0 * len(ice_other) / max(len(ice_names), 1))
    all_other_pct = (100.0 * len(all_other) / max(len(all_names), 1))
    print(f"ICE coverage:  {len(ice_names) - len(ice_other)}/{len(ice_names)} classified ({len(ice_other)} corporate_other = {ice_other_pct:.1f}%)")
    print(f"All coverage:  {len(all_names) - len(all_other)}/{len(all_names)} classified ({len(all_other)} corporate_other = {all_other_pct:.1f}%)")
    if ice_other:
        print("Unclassified ICE samples:", ice_other[:40])
    if all_other:
        print("Unclassified DTCC/All samples:", all_other[:40])

    return registry


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build and enrich data/issuer_taxonomy.json.")
    parser.add_argument("--out", type=Path, default=itax.DEFAULT_TAXONOMY_PATH, help="Output JSON registry path")
    parser.add_argument("--offline", action="store_true", help="Skip live SEC EDGAR HTTP fetches")
    parser.add_argument("--max-sec-fetches", type=int, default=120, help="Cap new live SEC submission fetches per run")
    args = parser.parse_args(argv)

    registry = build_registry(offline=args.offline, max_sec_fetches=args.max_sec_fetches)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = args.out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(registry, indent=2, sort_keys=False) + "\n", encoding="utf-8")
    os.replace(tmp, args.out)
    print(f"Wrote {args.out} ({args.out.stat().st_size / 1024.0:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
