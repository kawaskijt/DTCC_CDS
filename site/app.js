(() => {
  "use strict";

  const GH_OWNER = "kawaskijt";
  const GH_REPO = "DTCC_CDS";
  const GH_WORKFLOW = "deploy.yml";
  const GH_TOKEN_KEY = "dtcc_gh_pat";

  const TENOR_ORDER = ["6M", "1Y", "2Y", "3Y", "4Y", "5Y", "7Y", "10Y", ">10Y"];
  const LIQUID_TENORS = ["1Y", "2Y", "3Y", "5Y", "7Y", "10Y"];
  const TENOR_YEARS = { "6M": 0.5, "1Y": 1, "2Y": 2, "3Y": 3, "4Y": 4, "5Y": 5, "7Y": 7, "10Y": 10, ">10Y": 15 };
  const SUBORDINATED_RECOVERY = 0.20;
  const ISSUER_RECOVERY_OVERRIDES = {
    XEROX: 0.20,
    "ALTICE FINCO": 0.15,
    CSC: 0.15,
    "CSC HOLDINGS": 0.15,
    HERTZ: 0.15,
    IHEARTCOMMUNICATIONS: 0.15,
  };
  const ENTITY_TOKEN_EXPAND = {
    MTR: "MOTOR",
    CR: "CREDIT",
    COMMS: "COMMUNICATIONS",
    COMM: "COMMUNICATIONS",
    CAP: "CAPITAL",
    HLDGS: "HOLDINGS",
    HLDG: "HOLDINGS",
    INTL: "INTERNATIONAL",
    FIN: "FINANCE",
    SVCS: "SERVICES",
    SVC: "SERVICE",
    TECH: "TECHNOLOGY",
    SYS: "SYSTEMS",
    INDS: "INDUSTRIES",
    MFG: "MANUFACTURING",
    MGMT: "MANAGEMENT",
    PRODS: "PRODUCTS",
    PTNRS: "PARTNERS",
    PROPS: "PROPERTIES",
  };
  const ENTITY_SUFFIX_RE =
    /\s+(?:PUBLIC\s+LIMITED\s+COMPANY|DESIGNATED\s+ACTIVITY\s+COMPANY|CORPORATION|CORP|INCORPORATED|INC|LIMITED|LTD|COMPANY|CO|PLC|L\s*L\s*C|LLC|L\s*P|LP|LLP|N\s*V|NV|B\s*V|BV|S\s*A\s*R\s*L|SARL|S\s*A\s*S|SAS|S\s*P\s*A|SPA|S\s*A|SA|A\s*G|AG|A\s*S|AS|S\s*E|SE|GMBH|KGAA|DAC|AB|ASA|OYJ|AKTIENGESELLSCHAFT|AKTIEBOLAGET|AKTIEBOLAG|HOLDINGS?|GROUP|GRP|USA|U\s*S\s*A|U\s*S)$/;
  const ENTITY_ALIAS_MAP = {
    WHR: "WHIRLPOOL",
    AMD: "ADVANCED MICRO DEVICES",
    IBM: "INTERNATIONAL BUSINESS MACHINES",
    NVDA: "NVIDIA",
    INTC: "INTEL",
    MSFT: "MICROSOFT",
    AMZN: "AMAZON",
    ORCL: "ORACLE",
    NFLX: "NETFLIX",
    DIS: "WALT DISNEY",
    BA: "BOEING",
    GM: "GENERAL MOTORS",
    GE: "GENERAL ELECTRIC",
    STLA: "STELLANTIS",
    SFTBY: "SOFTBANK",
    SFTBF: "SOFTBANK",
    NEE: "NEXTERA ENERGY",
    AVGO: "BROADCOM",
    STM: "STMICROELECTRONICS",
    TSM: "TAIWAN SEMICONDUCTOR MANUFACTURING",
    TSMC: "TAIWAN SEMICONDUCTOR MANUFACTURING",
    BABA: "ALIBABA",
    VZ: "VERIZON COMMUNICATIONS",
    CMCSA: "COMCAST",
    JPM: "JPMORGAN CHASE",
    BAC: "BANK OF AMERICA",
    GS: "GOLDMAN SACHS",
    MS: "MORGAN STANLEY",
    WFC: "WELLS FARGO",
    AXP: "AMERICAN EXPRESS",
    COF: "CAPITAL ONE FINANCIAL",
    PG: "PROCTER AND GAMBLE",
    UNH: "UNITEDHEALTH",
    CSCO: "CISCO SYSTEMS",
    F: "FORD MOTOR",
    XOM: "EXXON MOBIL",
    CVX: "CHEVRON",
  };
  const ENTITY_ACRONYMS = new Set([
    "IBM", "AMD", "RTX", "UBS", "CSX", "APA", "NVIDIA", "HP", "HPE", "GE", "GM",
    "AT", "AES", "AIG", "AEP", "BBVA", "BNP", "BP", "BT", "CNA", "CNH", "CVS",
    "DISH", "EOG", "EQT", "GMAC", "HSBC", "ING", "ITC", "JPM", "KPN", "LVMH",
    "MGM", "MPT", "MTN", "NRG", "NXP", "OXY", "PNC", "PPG", "RBS", "RWE", "SAP",
    "STM", "TDC", "TEVA", "TJX", "TSMC", "UPS", "VFC", "WPP", "YPF", "PLC", "LLC",
    "LP", "NV", "BV", "SA", "AG", "SE", "AB", "DAC", "USA", "UK",
  ]);
  const entityKeyCache = new Map();
  function resolveEntityKey(issuer) {
    const raw = String(issuer || "").trim();
    if (!raw) return "UNKNOWN";
    const cached = entityKeyCache.get(raw);
    if (cached !== undefined) return cached;

    let s = raw.replace(/\s*\(Sub\)\s*$/i, "");
    s = s.replace(/\/\s*The\s*$/i, "");
    s = s.replace(/\bAT\s*&\s*T\b/gi, "AT AND T");
    s = s.replace(/\bInc\.?\s+4T$/i, "Inc");
    s = s.replace(/&/g, " AND ");
    s = s.replace(/[.,;:'"/\\()\-]+/g, " ");
    s = s.replace(/\s+/g, " ").trim().toUpperCase();
    s = s.replace(/^THE\s+/, "");
    s = s.replace(/\bSOCIETA\s+PER\s+AZIONI\b/g, "SPA");
    s = s.replace(/\bSOCIEDAD\s+ANONIMA\b/g, "SA");
    s = s.replace(/\bSOCIETE\s+ANONYME\b/g, "SA");
    s = s.replace(/\bL\s+L\s+C\b/g, "LLC");
    s = s.replace(/\bL\s+P\b/g, "LP");
    s = s.replace(/\bN\s+V\b/g, "NV");
    s = s.replace(/\bB\s+V\b/g, "BV");
    s = s.replace(/\bS\s+A\s+R\s+L\b/g, "SARL");
    s = s.replace(/\bS\s+P\s+A\b/g, "SPA");
    s = s.replace(/\bS\s+A\s+S\b/g, "SAS");
    s = s.replace(/\bS\s+A\b/g, "SA");
    s = s.replace(/\bA\s+G\b/g, "AG");
    s = s.replace(/\bS\s+E\b/g, "SE");

    s = s
      .split(" ")
      .map((tok) => ENTITY_TOKEN_EXPAND[tok] || tok)
      .join(" ");

    let prev = null;
    while (prev !== s) {
      prev = s;
      s = s.replace(ENTITY_SUFFIX_RE, "").trim();
    }
    const mapped = ENTITY_ALIAS_MAP[s] || s || raw.toUpperCase();
    entityKeyCache.set(raw, mapped);
    return mapped;
  }
  const THEME_DEFAULT = { key: "corporate_other", label: "Corporate (Other)", recovery: 0.40, cls: "theme-corp" };
  const THEME_DEFS = [
    { key: "hyperscaler", label: "Hyperscaler", recovery: 0.40, cls: "theme-ai", pattern: /(?:^META$|\b(?:MICROSOFT|ALPHABET|GOOGLE|AMAZON|META PLATFORMS|ORACLE|APPLE INC|ALIBABA|BAIDU|TENCENT|OPENAI|ANTHROPIC|XAI)\b)/i },
    { key: "neocloud", label: "Neocloud", recovery: 0.30, cls: "theme-neo", pattern: /\b(?:COREWEAVE|NEBIUS|CRUSOE|LAMBDA LABS|APPLIED DIGITAL|IREN|CORE SCIENTIFIC|TERAWULF|CIPHER MINING)\b/i },
    { key: "datacenter", label: "Data Center", recovery: 0.48, cls: "theme-dc", pattern: /\b(?:EQUINIX|DIGITAL REALTY|IRON MOUNTAIN|CYRUSONE|VANTAGE DATA|SWITCH INC|QTS REALTY|GDS HOLDINGS|VERTIV)\b/i },
    { key: "semiconductors", label: "Semiconductors", recovery: 0.38, cls: "theme-semi", pattern: /\b(?:NVIDIA|BROADCOM\w*|ADVANCED MICRO DEVICES|AMD\b|INTEL\b|QUALCOMM|TEXAS INSTRUMENTS|MICRON TECH|ANALOG DEVICES|NXP SEMI|MARVELL TECH|ON SEMI|MICROCHIP|SKYWORKS|QORVO|WESTERN DIGITAL|SEAGATE|AMKOR|TAIWAN SEMICONDUCTOR|TSMC\b|ASML|INFINEON|STMICRO|RENESAS|SK HYNIX|SAMSUNG ELECTRONICS|TOKYO ELECTRON|APPLIED MATERIALS|LAM RESEARCH|KLA CORP|KLA CORPORATION|ARM HOLDINGS|GLOBALFOUNDRIES|MONOLITHIC POWER|SEMICONDUCTOR|MICROELECTRONICS)/i },
    { key: "ai_infra", label: "AI Hardware & Networking", recovery: 0.38, cls: "theme-aiinfra", pattern: /\b(?:DELL\b|HPE\b|HEWLETT PACKARD ENTERPRISE|SUPER MICRO|ARISTA|CISCO|JUNIPER NETWORKS|AMPHENOL|CORNING|SOFTBANK|INTERNATIONAL BUSINESS MACHINES|IBM\b|SCHNEIDER ELECTRIC|EATON)\b/i },
    { key: "ai_power", label: "AI Power (IPPs)", recovery: 0.50, cls: "theme-aipwr", pattern: /\b(?:VISTRA|CONSTELLATION(?!\s+BRANDS)|TALEN ENERGY|CALPINE|NRG\b|NRG ENERGY|GE VERNOVA|NEXTERA)\b/i },
    { key: "sovereign", label: "Sovereign", recovery: 0.25, cls: "theme-sov", pattern: /(?:\b(?:REPUBLIC(?!\s+SERVICES)|REPUBLIQUE|REPUBBLICA|REPUBLICA|REPÚBLICA|KINGDOM|SULTANATE|EMIRATE|FEDERATIVE|COMMONWEALTH OF|STATE OF (?:QATAR|ISRAEL|KUWAIT|BAHRAIN)|GOVERNMENT OF|MINISTRY OF (?:FINANCE|ECONOMY)|NATIONAL TREASURY|UNITED MEXICAN STATES|HELLENIC|PRESIDENCE)\b|^(?:JAPAN|MALAYSIA|ABU DHABI|INDONESIA|CHILE|PERU|PANAMA|MEXICO|BRAZIL|COLOMBIA|ARGENTINA|ARGENTINE|TURKEY|TÜRKIYE|SOUTH AFRICA|CHINA|ITALY|SPAIN|FRANCE|GERMANY|IRELAND|PORTUGAL|BELGIUM|AUSTRIA|FINLAND|POLAND|HUNGARY|ROMANIA|CROATIA|SERBIA|BULGARIA|QATAR|ISRAEL|MOROCCO|EGYPT|NIGERIA|KENYA|URUGUAY|ECUADOR|PHILIPPINES|VIETNAM|THAILAND|BAHRAIN|OMAN|SAUDI ARABIA)$)/i },
    { key: "power", label: "Power & Utilities", recovery: 0.55, cls: "theme-pwr", pattern: /\b(?:ELECTRICITE DE FRANCE|EDF\b|ENEL|IBERDROLA|NATIONAL GRID|E\.ON|RWE\b|FORTUM|VEOLIA|ENGIE|NATURGY|(?<!NORFOLK\s)SOUTHERN\s+CO(?:\.|MPANY|\/|\b)|DOMINION ENERGY|EXELON|AMERICAN ELECTRIC POWER|AEP\b|PG&E|PACIFIC GAS|EDISON INT|SOUTHERN CALIFORNIA EDISON|DUKE ENERGY|SEMPRA|CONSOLIDATED EDISON|FIRSTENERGY|ENTERGY|PPL CORP|XCEL ENERGY|PUBLIC SERVICE ENTERPRISE|AES CORP|THE AES\b|TRANSALTA|BROOKFIELD RENEWABLE|ORSTED|SSE PLC|CENTRICA|ENDESA|TERNA|RED ELECTRICA|ALGONQUIN|NISOURCE|CENTERPOINT|AMEREN|EVERGY|DTE ENERGY|CMS ENERGY|PINNACLE WEST|ALLIANT ENERGY|ATMOS ENERGY|WEC ENERGY|(?<!GENERAL\s)(?<!SCHNEIDER\s)(?<!EMERSON\s)ELECTRIC(?:\s+(?:POWER|CO|CORP|LIGHT|UTILITY|ENERGY|INC)|ITY|ITE|IDAD)?\b|POWER|UTILITIES)/i },
    { key: "automotive", label: "Automotive", recovery: 0.36, cls: "theme-auto", pattern: /\b(?:FORD MOTOR|GENERAL MOTORS|STELLANTIS|VOLKSWAGEN|TESLA\b|BAYERISCHE MOTOREN|BMW\b|MERCEDES-BENZ|DAIMLER|NISSAN MOTOR|TOYOTA|HONDA MOTOR|HYUNDAI MOTOR|KIA CORP|RENAULT|VOLVO|JAGUAR LAND ROVER|PORSCHE|FERRARI|ASTON MARTIN|GOODYEAR|BRIDGESTONE|MICHELIN|CONTINENTAL\s+(?:AKTIEN|AG|RUBBER)|BORGWARNER|VALEO|SCHAEFFLER|ZF EUROPE|ZF FRIEDRICHSHAFEN|AMERICAN AXLE|MAGNA INT|APTIV|LEAR CORP|ADIENT|DANA INC|AUTOLIV|FORVIA|FAURECIA|AVIS BUDGET|HERTZ|ENTERPRISE HOLDINGS|CARVANA|AUTONATION|PENSKE AUTO|LITHIA MOTORS|CARMAX|ALLISON TRANSMISSION|AUTOMOTIVE|MOTOR\s+CO)/i },
    { key: "airlines_travel", label: "Airlines & Travel", recovery: 0.28, cls: "theme-air", pattern: /\b(?:AMERICAN AIRLINES|UNITED AIRLINES|DELTA AIR LINES|SOUTHWEST AIRLINES|JETBLUE|ALASKA AIR|SPIRIT AIRLINES|FRONTIER GROUP|LUFTHANSA|AIR FRANCE|AF KLM|AIR\s*FR\.|INTERNATIONAL CONSOLIDATED AIRLINES|BRITISH AIRWAYS|RYANAIR|EASYJET|QANTAS|AIR CANADA|SINGAPORE AIRLINES|CATHAY PACIFIC|ANA HOLDINGS|JAPAN AIRLINES|AIRLINES|AIRWAYS|ROYAL CARIBBEAN|CARNIVAL|NCL CORP|NORWEGIAN CRUISE|VIKING CRUISES|CRUISE|TUI AG|TUI CRUISES|EXPEDIA|BOOKING|AIRBNB|SABRE|HILTON|MARRIOTT|HYATT|ACCOR|INTERCONTINENTAL HOTELS|WYNDHAM|CHOICE HOTELS|MGM RESORTS|CAESARS|WYNN RESORTS|LAS VEGAS SANDS|BOYD GAMING|PENN ENTERTAINMENT|GENTING|FLUTTER|DRAFTKINGS|ENTAIN|DARDEN RESTAURANTS|YUM! BRANDS|MCDONALD|STARBUCKS|CHIPOTLE|RESTAURANT BRANDS|WENDY|DOMINO.S|MOTION FINCO|MOTION BONDCO|MERLIN ENTERTAINMENTS|SIX FLAGS|CEDAR FAIR|LIVE NATION)/i },
    { key: "real_estate", label: "Real Estate", recovery: 0.45, cls: "theme-re", pattern: /\b(?:MPT OPERATING|MEDICAL PROPERTIES|SIMON PROPERTY|HOST HOTELS|UNIBAIL-RODAMCO|SERVICE PROPERTIES|PROLOGIS|PUBLIC STORAGE|WELLTOWER|VENTAS|REALTY INCOME|AVALONBAY|EQUITY RESIDENTIAL|BOSTON PROPERTIES|BXP\b|VORNADO|SL GREEN|KIMCO|FEDERAL REALTY|REGENCY CENTERS|OMEGA HEALTHCARE|SABRA HEALTH|PARK HOTELS|INVITATION HOMES|AMERICAN HOMES 4 RENT|CROWN CASTLE|AMERICAN TOWER|SBA COMMUNICATIONS|WEYERHAEUSER|RAYONIER|POTLATCH|CBRE|JONES LANG|ANYWHERE REAL ESTATE|CUSHMAN|BROOKFIELD PROPERTY|AROUNDTOWN|VONOVIA|LEG IMMOBILIEN|CASTELLUM|FASTIGHETS|HEIMSTADEN|CPI PROPERTY|LENNAR|D\.R\. HORTON|TOLL BROTHERS|PULTEGROUP|KB HOME|BEAZER HOMES|HOVNANIAN|MERITAGE HOMES|TAYLOR MORRISON|NVR INC|TRI POINTE|ADLER REAL ESTATE|REAL ESTATE|REALTY|REIT|PROPERTIES TRUST|PROPERTY GROUP)/i },
    { key: "energy", label: "Energy & Oil/Gas", recovery: 0.42, cls: "theme-eng", pattern: /(?:VENTURE_GLOBAL|\b(?:PETROLEOS MEXICANOS|PEMEX|PETROBRAS|PETROLEO BRASILEIRO|EXXON|CHEVRON|CONOCOPHILLIPS|OCCIDENTAL PETROLEUM|DEVON ENERGY|EOG RESOURCES|PIONEER NATURAL|DIAMONDBACK|HESS CORP|APA CORP|APACHE|OVINTIV|MURPHY OIL|SM ENERGY|MARATHON OIL|MARATHON PETROLEUM|VALERO|PHILLIPS 66|HF SINCLAIR|PBF ENERGY|CHESAPEAKE|EXPAND ENERGY|EQT CORP|ANTERO|RANGE RESOURCES|SOUTHWESTERN ENERGY|COTERRA|PERMIAN RESOURCES|CHORD ENERGY|CIVITAS|MATADOR|HILCORP|VENTURE GLOBAL|CHENIERE|ENBRIDGE|KINDER MORGAN|WILLIAMS COMPANIES|TRANSCANADA|TC ENERGY|ONEOK|ENERGY TRANSFER|ENTERPRISE PRODUCTS|TARGA RESOURCES|PLAINS ALL AMERICAN|WESTERN MIDSTREAM|PEMBINA|HALLIBURTON|SCHLUMBERGER|SLB\b|BAKER HUGHES|TRANSOCEAN|VALARIS|NOBLE CORP|NABORS|WEATHERFORD|TECHNIPFMC|SAIPEM|SUBSEA 7|BP P\.L\.C|BP CAPITAL|SHELL PLC|ROYAL DUTCH SHELL|TOTALENERGIES|TOTAL SA|REPSOL|ENI S\.P\.A|EQUINOR|GALP|OMV AG|SUNCOR|CANADIAN NATURAL RESOURCES|CENOVUS|IMPERIAL OIL|SANTOS|WOODSIDE|INPEX|ARAMCO|QATARENERGY|ECOPETROL|YPF|PETROLEUM|OIL\s+&\s+GAS|PIPELINES|DRILLING|OFFSHORE))/i },
    { key: "healthcare", label: "Healthcare & Pharma", recovery: 0.35, cls: "theme-hc", pattern: /\b(?:HCA\b|TENET HEALTHCARE|COMMUNITY HEALTH SYSTEMS|UNIVERSAL HEALTH|LIFEPOINT|CHS\/COMMUNITY|SELECT MEDICAL|ACADIA HEALTHCARE|DAVITA|FRESENIUS|MEDLINE|BAXTER|BECTON DICKINSON|BOSTON SCIENTIFIC|MEDTRONIC|STRYKER|ABBOTT|ZIMMER BIOMET|EDWARDS LIFESCIENCES|ALCON|THERMO FISHER|DANAHER|AGILENT|ILLUMINA|IQVIA|QUEST DIAGNOSTICS|LABCORP|LABORATORY CORP|CVS HEALTH|UNITEDHEALTH|CIGNA|ELEVANCE|ANTHEM|HUMANA|CENTENE|MOLINA HEALTHCARE|MCKESSON|CARDINAL HEALTH|AMERISOURCEBERGEN|CENCORA|WALGREENS|PFIZER|AMGEN|ABBVIE|JOHNSON & JOHNSON|MERCK|ELI LILLY|BRISTOL-MYERS|GILEAD|BIOGEN|REGENERON|MODERNA|VERTEX|VIATRIS|ORGANON|ZOETIS|BAUSCH HEALTH|VALEANT|TEVA PHARMA|JAZZ PHARMA|PERRIGO|CATALENT|ASTRAZENECA|GLAXOSMITHKLINE|GSK\b|SANOFI|NOVARTIS|ROCHE\b|BAYER\b|NOVO NORDISK|TAKEDA|ASTELLAS|DAIICHI SANKYO|EISAI|GRIFOLS|NIDDA HEALTHCARE|STADA|LONZA|PHARMA|PHARMACEUTICAL|PHARMACEUTICALS|HEALTHCARE|BIOTECH|THERAPEUTICS|BIOSCIENCES|HOSPITALS?)/i },
    { key: "telecom_media", label: "Telecom & Media", recovery: 0.38, cls: "theme-tmt", pattern: /(?:IHEART|\b(?:AT&T|VERIZON|T-MOBILE|SPRINT|COMCAST|CHARTER COMM|CCO HOLDINGS|ALTICE|CSC HOLDINGS|CABLEVISION|DISH NETWORK|ECHOSTAR|DIRECTV|FRONTIER COMM|LUMEN TECH|CENTURYLINK|WINDSTREAM|CONSOLIDATED COMM|UNITI GROUP|COGENT|VIRGIN MEDIA|ZIGGO|LIBERTY GLOBAL|LIBERTY LATIN|VODAFONE|BRITISH TELECOM|BT GROUP|DEUTSCHE TELEKOM|ORANGE SA|TELEFONICA|TELECOM ITALIA|FIBERCOP|KONINKLIJKE KPN|KPN\b|SWISSCOM|TELIA|TELENOR|ELISA OYJ|CELLNEX|INWIT|ILIAD|SUNRISE HOLDCO|PROXIMUS|SFR\b|ROGERS COMM|BCE INC|BELL CANADA|TELUS|QUEBECOR|NTT|KDDI|RAKUTEN|SINGTEL|AMERICA MOVIL|MILLICOM|SES\b|EUTELSAT|INTELSAT|VIASAT|NETFLIX|WALT DISNEY|PARAMOUNT|VIACOM|WARNERMEDIA|WARNER BROS|DISCOVERY|FOX CORP|NBCUNIVERSAL|SONY|UNIVERSAL MUSIC|SPOTIFY|SIRIUS XM|CUMULUS|TEGNA|NEXSTAR|SINCLAIR BROADCAST|GRAY TELEVISION|UNIVISION|AMC NETWORKS|AMC ENTERTAINMENT|CINEMARK|WPP\b|OMNICOM|PUBLICIS|INTERPUBLIC|HAVAS|PEARSON|RELX|WOLTERS KLUWER|THOMSON REUTERS|NEWS CORP|NEW YORK TIMES|BERTELSMANN|VIVENDI|ITV PLC|PROSIEBENSAT|COX COMM|TELECOM|TELECOMMUNICATIONS|TELEKOM|BROADCASTING|MEDIA))/i },
    { key: "office_print", label: "Commercial Print & Office", recovery: 0.32, cls: "theme-ind", pattern: /\b(?:XEROX|CANON|RICOH|PITNEY BOWES|KONICA MINOLTA|DIEBOLD NIXDORF|DONNELLEY|QUAD\/GRAPHICS)\b/i },
    { key: "tech_software", label: "Tech & Software", recovery: 0.38, cls: "theme-tech", pattern: /\b(?:SANMINA|JABIL|FLEX LTD|ARROW ELECTRONICS|AVNET|HP INC|HEWLETT PACKARD|MOTOROLA|NOKIA|ERICSSON|NEC CORP|FUJITSU|PANASONIC|HITACHI|TOSHIBA|UNISYS|DXC TECH|LEIDOS|SAIC|BOOZ ALLEN|ACCENTURE|CAPGEMINI|ATOS|WORLDLINE|NEXI|FISERV|FIDELITY NATIONAL INFO|GLOBAL PAYMENTS|PAYPAL|SALESFORCE|ADOBE|INTUIT|SERVICENOW|WORKDAY|AUTODESK|SYNOPSYS|CADENCE|CROWDSTRIKE|PALO ALTO NETWORKS|FORTINET|GEN DIGITAL|NORTONLIFELOCK|SYMANTEC|CLOUD SOFTWARE|CITRIX|TIBCO|VMWARE|OPEN TEXT|ION PLATFORM|AMADEUS|UBER TECH|LYFT|DOORDASH|SNAP INC|PINTEREST|EBAY|SOFTWARE|(?<!SPACE EXPLORATION\s)TECHNOLOGIES\b)/i },
    { key: "retail_consumer", label: "Retail & Consumer", recovery: 0.30, cls: "theme-ret", pattern: /\b(?:WALMART|TARGET CORP|COSTCO|KROGER|ALBERTSONS|AHOLD DELHAIZE|CARREFOUR|CARRE\.|CARRF\b|CASINO GUICHARD|TESCO|SAINSBURY|BELLIS ACQUISITION|ASDA|MARKS AND SPENCER|MARKS & SPENCER|METRO AG|SEVEN & I|AEON CO|HOME DEPOT|LOWE.S|BEST BUY|AUTOZONE|O.REILLY AUTO|ADVANCE AUTO|TRACTOR SUPPLY|STAPLES|OFFICE DEPOT|KOHL.S|MACY.S|NORDSTROM|DILLARD.S|GAP INC|THE GAP|VICTORIA.S SECRET|BATH & BODY WORKS|L BRANDS|TJX|ROSS STORES|BURLINGTON|DOLLAR GENERAL|DOLLAR TREE|FIVE BELOW|FOOT LOCKER|DICK.S SPORTING|WAYFAIR|CHEWY|QVC|QRATE|NEXT PLC|KINGFISHER|INDITEX|FAST RETAILING|ADIDAS|PUMA|NIKE|VF CORP|PVH CORP|RALPH LAUREN|TAPESTRY|CAPRI HOLDINGS|LEVI STRAUSS|UNDER ARMOUR|HANESBRANDS|LVMH|KERING|HERMES|RICHEMONT|BURBERRY|ESSILORLUXOTTICA|WHIRLPOOL|ELECTROLUX|NEWELL BRANDS|MATTEL|HASBRO|LEGGETT & PLATT|TEMPUR SEALY|MOHAWK|PROCTER & GAMBLE|UNILEVER|HENKEL|COLGATE|KIMBERLY-CLARK|CLOROX|CHURCH & DWIGHT|RECKITT|ESTEE LAUDER|COTY|L.OREAL|BEIERSDORF|NESTLE|PEPSICO|COCA-COLA|MONDELEZ|KRAFT HEINZ|GENERAL MILLS|KELLOGG|KELLANOVA|CONAGRA|CAMPBELL|HERSHEY|MARS INC|SMUCKER|MCCORMICK|POST HOLDINGS|TYSON FOODS|PILGRIM.S PRIDE|HORMEL|LAMB WESTON|BUNGE|ARCHER-DANIELS|LOUIS DREYFUS|CARGILL|SUEDZUCKER|BARRY CALLEBAUT|DANONE|ASSOCIATED BRITISH FOODS|ANHEUSER-BUSCH|AB INBEV|MOLSON COORS|HEINEKEN|CARLSBERG|CONSTELLATION BRANDS|DIAGEO|PERNOD|BROWN-FORMAN|BACARDI|ALTRIA|PHILIP MORRIS|BRITISH AMERICAN TOBACCO|IMPERIAL BRANDS|JAPAN TOBACCO|SYSCO|US FOODS|PERFORMANCE FOOD|SUPERMARKETS?|RETAIL|FOODS|BEVERAGES?|BREWING|TOBACCO)/i },
    { key: "materials_mining", label: "Materials & Packaging", recovery: 0.38, cls: "theme-mat", pattern: /\b(?:DOMTAR|INTERNATIONAL PAPER|WESTROCK|SMURFIT|STORA ENSO|UPM-KYMMENE|NIPPON PAPER|OJI HOLDINGS|MONDI|PACKAGING CORP|GRAPHIC PACKAGING|ARDAGH|OI EUROPEAN|OWENS-ILLINOIS|O-I GLASS|BALL CORP|CROWN HOLDINGS|BERRY GLOBAL|SEALED AIR|AMCOR|APTARGROUP|SILGAN|SONOCO|PACTIV|NOVELIS|ALCOA|KAISER ALUMINUM|CENTURY ALUMINUM|ARCELORMITTAL|UNITED STATES STEEL|U\.S\. STEEL|NUCOR|STEEL DYNAMICS|CLEVELAND-CLIFFS|NIPPON STEEL|JFE HOLDINGS|POSCO|THYSSENKRUPP|SSAB|VOESTALPINE|FREEPORT-MCMORAN|NEWMONT|BARRICK|AGNICO EAGLE|KINROSS|ANGLOGOLD|GOLD FIELDS|SOUTHERN COPPER|ANTOFAGASTA|TECK RESOURCES|FIRST QUANTUM|LUNDIN MINING|RIO TINTO|BHP\b|VALE SA|VALE OVERSEAS|ANGLO AMERICAN|GLENCORE|SOUTH32|FORTESCUE|MOSAIC|NUTRIEN|CF INDUSTRIES|YARA|INEOS|DOW CHEMICAL|THE DOW\b|DUPONT|LYONDELLBASELL|WESTLAKE|OLIN CORP|CELANESE|EASTMAN CHEM|HUNTSMAN|ASHLAND|AVIENT|CHEMOURS|TRONOX|CABOT CORP|RPM INT|SHERWIN-WILLIAMS|PPG IND|AXALTA|AKZO NOBEL|BASF|COVESTRO|LANXESS|EVONIK|SOLVAY|SYENSQO|ARKEMA|CLARIANT|AIR LIQUIDE|LINDE|AIR PRODUCTS|ECOLAB|INTL FLAVORS|GIVAUDAN|DSM-FIRMENICH|SHIN-ETSU|MITSUBISHI CHEM|SUMITOMO CHEM|ASAHI KASEI|TORAY|HEIDELBERG MATERIALS|HEIDELBERGCEMENT|HOLCIM|LAFARGE|CEMEX|CRH PLC|SAINT-GOBAIN|VULCAN MATERIALS|MARTIN MARIETTA|EAGLE MATERIALS|OWENS CORNING|BUILDERS FIRSTSOURCE|STANDARD BUILDING|JAMES HARDIE|MASCO|FORTUNE BRANDS|LOUISIANA-PACIFIC|BOISE CASCADE|PACKAGING|CHEMICALS?|MINING|STEEL|ALUMINUM|CEMENT|PAPER)/i },
    { key: "industrials", label: "Industrials & Aerospace", recovery: 0.38, cls: "theme-ind", pattern: /\b(?:SPACE EXPLORATION|SPACEX|BOEING|AIRBUS|LOCKHEED MARTIN|NORTHROP GRUMMAN|RAYTHEON|RTX\b|GENERAL DYNAMICS|L3HARRIS|HUNTINGTON INGALLS|TEXTRON|TRANSDIGM|SPIRIT AEROSYSTEMS|HOWMET|HEICO|BOMBARDIER|EMBRAER|ROLLS-ROYCE|BAE SYSTEMS|THALES|LEONARDO|SAFRAN|MTU AERO|RHEINMETALL|CATERPILLAR|DEERE|CNH INDUSTRIAL|AGCO|CUMMINS|PACCAR|TRATON|DAIMLER TRUCK|KOMATSU|KUBOTA|SANDVIK|ATLAS COPCO|EPIROC|HONEYWELL|GENERAL ELECTRIC|SIEMENS|ABB LTD|EMERSON|ROCKWELL|PARKER-HANNIFIN|ILLINOIS TOOL|DOVER CORP|FORTIVE|INGERSOLL RAND|XYLEM|CARRIER GLOBAL|OTIS WORLDWIDE|TRANE TECH|JOHNSON CONTROLS|LENNOX|REXEL|WESCO|GRAINGER|FASTENAL|UNITED RENTALS|ASHTEAD|HERC HOLDINGS|ALSTOM|WABTEC|KNORR-BREMSE|UNION PACIFIC|CSX CORP|NORFOLK SOUTHERN|BURLINGTON NORTHERN|BNSF|CANADIAN NATIONAL|CANADIAN PACIFIC|FEDEX|UNITED PARCEL SERVICE|UPS\b|DEUTSCHE POST|DHL\b|POSTNL|ROYAL MAIL|INTERNATIONAL DISTRIBUTIONS|DSV\b|KUEHNE|ROBINSON|XPO INC|GXO LOGISTICS|RYDER SYSTEM|MAERSK|CMA CGM|HAPAG-LLOYD|ZIM INTEGRATED|STENA|ADECCO|MANPOWER|RANDSTAD|SECURITAS|BRINK.S|WASTE MANAGEMENT|REPUBLIC SERVICES|WASTE CONNECTIONS|CLEAN HARBORS|STERICYCLE|GFL ENVIRONMENTAL|CINTAS|ARAMARK|COMPASS GROUP|SODEXO|ISS A\/S|RENTOKIL|VERISK|EQUIFAX|EXPERIAN|TRANSUNION|AEROSPACE|DEFENSE|RAILWAY|LOGISTICS|SHIPPING)/i },
    { key: "financials", label: "Financials", recovery: 0.35, cls: "theme-fin", pattern: /\b(?:JPMORGAN|GOLDMAN SACHS|MORGAN STANLEY|BANK OF AMERICA|MERRILL LYNCH|CITIGROUP|CITIBANK|WELLS FARGO|U\.S\. BANCORP|PNC FINANCIAL|TRUIST|CAPITAL ONE|AMERICAN EXPRESS|DISCOVER FINANCIAL|SYNCHRONY|ALLY FINANCIAL|SLM CORP|NAVIENT|ONEMAIN|ARES CAPITAL|BLUE OWL|OWL ROCK|GOLUB|MAIN STREET CAPITAL|FS KKR|BLACKSTONE|BLACKROCK|KKR\b|APOLLO GLOBAL|CARLYLE|ARES MANAGEMENT|BROOKFIELD CORP|SANTANDER|BBVA|BANCO|BANK|BANCORP|BANCA|SPARKASSE|CAIXABANK|BNP PARIBAS|SOCIETE GENERALE|SG 5,250PCT|CREDIT AGRICOLE|BPCE|NATIXIS|COMMERZBANK|UNICREDIT|INTESA SANPAOLO|MEDIOBANCA|MONTE DEI PASCHI|UBS GROUP|UBS\b|CREDIT SUISSE|JULIUS BAER|BARCLAYS|HSBC|LLOYDS|NATWEST|STANDARD CHARTERED|NATIONWIDE BUILDING|ING GROEP|RABOBANK|ABN AMRO|KBC GROUP|DANSKE|NORDEA|SWEDBANK|HANDELSBANKEN|MACQUARIE|MITSUBISHI UFJ|SUMITOMO MITSUI|MIZUHO|NOMURA|DAIWA SECURITIES|BERKSHIRE HATHAWAY|CHARLES SCHWAB|FIDELITY|ROBINHOOD|CME GROUP|INTERCONTINENTAL EXCHANGE|NASDAQ|LONDON STOCK EXCHANGE|DEUTSCHE BOERSE|S&P GLOBAL|MOODY.S|MSCI|BLOCK FINANCIAL|BLOCK INC|ROCKET COMPANIES|PENNYMAC|UNITED WHOLESALE|MGIC|RADIAN GROUP|ESSENT|GENWORTH|ENACT HOLDINGS|METLIFE|PRUDENTIAL|AMERICAN INTERNATIONAL GROUP|AIG\b|CHUBB|TRAVELERS|ALLSTATE|PROGRESSIVE|HARTFORD|LINCOLN NATIONAL|PRINCIPAL FINANCIAL|VOYA|AFLAC|MANULIFE|SUN LIFE|GREAT-WEST|FAIRFAX|ALLIANZ|AXA\b|ASSICURAZIONI GENERALI|GENERALI|ZURICH INSURANCE|SWISS RE|MUENCHENER RUECK|MUNICH RE|HANNOVER RUECK|SCOR SE|AVIVA|LEGAL & GENERAL|PHOENIX GROUP|AEGON|NN GROUP|ASR NEDERLAND|CNP ASSURANCES|TOKIO MARINE|SOMPO|MS&AD|DAI-ICHI LIFE|PING AN|AIA GROUP|HUB INTERNATIONAL|MARSH & MCLENNAN|AON PLC|GALLAGHER|WILLIS TOWERS|ALLIANT HOLDINGS|BROWN & BROWN|INSURANCE|REINSURANCE|ASSURANCES|FINANCIAL SERVICES|BANCORPORATION)/i },
  ];
  const CORE_AI_THEME_KEYS = new Set([
    "hyperscaler",
    "neocloud",
    "datacenter",
    "semiconductors",
    "ai_infra",
    "ai_power",
  ]);
  function isCoreAiIssuer(issuer) {
    return CORE_AI_THEME_KEYS.has(classifyIssuerTheme(issuer).themeKey);
  }
  const themeCache = new Map();

  function classifyIssuerTheme(issuer) {
    const key = String(issuer || "");
    if (themeCache.has(key)) return themeCache.get(key);
    const isSub = /\(Sub\)\s*$/i.test(key);
    const base = isSub ? key.replace(/\s*\(Sub\)\s*$/i, "").trim() : key;
    let matched = THEME_DEFAULT;
    for (const def of THEME_DEFS) {
      if (def.pattern.test(base)) {
        matched = def;
        break;
      }
    }
    const normKey = resolveEntityKey(base);
    const overrideRec = !isSub && Object.prototype.hasOwnProperty.call(ISSUER_RECOVERY_OVERRIDES, normKey)
      ? ISSUER_RECOVERY_OVERRIDES[normKey]
      : null;
    const recovery = isSub ? SUBORDINATED_RECOVERY : overrideRec !== null ? overrideRec : matched.recovery;
    const info = {
      themeKey: matched.key,
      theme: matched.label,
      themeCls: matched.cls,
      recovery,
      recoveryPct: Math.round(recovery * 100),
      sectorRecovery: matched.recovery,
      sectorRecoveryPct: Math.round(matched.recovery * 100),
      hasRecoveryOverride: overrideRec !== null,
      isSub,
    };
    themeCache.set(key, info);
    return info;
  }

  function computeImpliedDefaultPct(spreadBps, tenorKey, riskRecovery, solverRecovery = null) {
    const yrs = TENOR_YEARS[tenorKey];
    if (!yrs || spreadBps === null || spreadBps === undefined || !Number.isFinite(spreadBps) || spreadBps <= 0) {
      return null;
    }
    const effR =
      solverRecovery !== null && solverRecovery !== undefined && Number.isFinite(solverRecovery) && solverRecovery < riskRecovery
        ? solverRecovery
        : riskRecovery;
    const lgd = Math.max(0.05, 1 - effR);
    const pd = (1 - Math.exp(-((spreadBps / 10000) * yrs) / lgd)) * 100;
    return Number(pd.toFixed(2));
  }

  function fmtDistressedPufNote(puf, effRec) {
    if (puf === null || puf === undefined || !Number.isFinite(puf) || puf < 50) return "";
    const recTxt = effRec !== null && effRec !== undefined && Number.isFinite(effRec)
      ? ` (Eff Rec ${Math.round(effRec * 100)}%)`
      : "";
    return `Clean PUF: ${fmtNum(puf, 1)}%${recTxt}`;
  }

  const THEME_ICONS = {
    hyperscaler: '<path d="M4.5 11.5h7.2a2.6 2.6 0 0 0 .3-5.18A3.8 3.8 0 0 0 4.8 5.6a2.9 2.9 0 0 0-.3 5.9z"/>',
    neocloud: '<path d="M9.1 1.8 3.5 9h4l-.6 5.2 5.6-7.2h-4l.6-5.2z"/>',
    datacenter: '<rect x="2.5" y="2.5" width="11" height="4" rx="1"/><rect x="2.5" y="9.5" width="11" height="4" rx="1"/><circle cx="5" cy="4.5" r=".6" fill="currentColor" stroke="none"/><circle cx="5" cy="11.5" r=".6" fill="currentColor" stroke="none"/>',
    semiconductors: '<rect x="4.5" y="4.5" width="7" height="7" rx="1"/><path d="M6.5 2v2.5M9.5 2v2.5M6.5 11.5V14M9.5 11.5V14M2 6.5h2.5M2 9.5h2.5M11.5 6.5H14M11.5 9.5H14"/>',
    ai_infra: '<circle cx="8" cy="3.2" r="1.6"/><circle cx="3.2" cy="12.2" r="1.6"/><circle cx="12.8" cy="12.2" r="1.6"/><path d="M7.1 4.6 4.1 10.7M8.9 4.6l3 6.1M4.8 12.2h6.4"/>',
    ai_power: '<path d="M8.5 1.8 4 8.2h3.5l-.8 6 4.8-6.8H8.1l.4-5.6z"/>',
    sovereign: '<path d="M2 6.2 8 2.5l6 3.7H2zM3.5 6.2v5.3M6.5 6.2v5.3M9.5 6.2v5.3M12.5 6.2v5.3M2 13.5h12"/>',
    power: '<circle cx="8" cy="8" r="2.2"/><path d="M8 2v2M8 12v2M2 8h2M12 8h2M3.8 3.8l1.4 1.4M10.8 10.8l1.4 1.4M12.2 3.8l-1.4 1.4M5.2 10.8l-1.4 1.4"/>',
    automotive: '<path d="M2.5 9.5l1.3-3.6A1.5 1.5 0 0 1 5.2 5h5.6a1.5 1.5 0 0 1 1.4.9l1.3 3.6v2.8h-1.8v-1H4.3v1H2.5V9.5z"/><circle cx="5" cy="9.2" r=".7" fill="currentColor" stroke="none"/><circle cx="11" cy="9.2" r=".7" fill="currentColor" stroke="none"/>',
    airlines_travel: '<path d="M14 2.5 2.5 7.2l4.2 1.6 1.6 4.2L14 2.5zM6.7 8.8l3.5-2.5"/>',
    real_estate: '<path d="M2.5 7.6 8 3l5.5 4.6V13a1 1 0 0 1-1 1h-9a1 1 0 0 1-1-1V7.6z"/><path d="M6.4 14v-3.5h3.2V14"/>',
    energy: '<path d="M8 2.2S3.5 7 3.5 10a4.5 4.5 0 0 0 9 0C12.5 7 8 2.2 8 2.2z"/>',
    healthcare: '<path d="M2.2 8h2.6l1.5-3.2 2.4 6.4 1.5-3.2h3.6"/>',
    telecom_media: '<circle cx="8" cy="11.2" r="1.1" fill="currentColor" stroke="none"/><path d="M5.4 8.6a3.7 3.7 0 0 1 5.2 0M3.2 6.4a6.8 6.8 0 0 1 9.6 0M8 12.3V14"/>',
    office_print: '<path d="M4.5 5.5V2.8h7v2.7M4.5 11.2H3a1 1 0 0 1-1-1V7a1.5 1.5 0 0 1 1.5-1.5h9A1.5 1.5 0 0 1 14 7v3.2a1 1 0 0 1-1 1h-1.5"/><rect x="4.5" y="9" width="7" height="4.5" rx=".6"/>',
    tech_software: '<path d="M5.5 4.5 2 8l3.5 3.5M10.5 4.5 14 8l-3.5 3.5M9.1 3.2 6.9 12.8"/>',
    retail_consumer: '<path d="M3.2 6h9.6l-.8 7.5H4L3.2 6z"/><path d="M5.8 6V4.6a2.2 2.2 0 0 1 4.4 0V6"/>',
    materials_mining: '<path d="M8 2 13.2 5v6L8 14l-5.2-3V5L8 2z"/><path d="M8 8v6M8 8l5.2-3M8 8 2.8 5"/>',
    industrials: '<circle cx="8" cy="8" r="2.1"/><path d="M8 2.2v1.6M8 12.2v1.6M2.2 8h1.6M12.2 8h1.6M3.9 3.9l1.1 1.1M11 11l1.1 1.1M12.1 3.9 11 5M5 11l-1.1 1.1"/>',
    financials: '<path d="M8 2v12M10.6 4.7c-.4-.9-1.4-1.4-2.6-1.4-1.6 0-2.7.8-2.7 2s1.1 1.8 2.7 2.2c1.6.4 2.7 1 2.7 2.3s-1.1 2.2-2.8 2.2c-1.4 0-2.5-.6-2.9-1.7"/>',
    corporate_other: '<rect x="2.5" y="5" width="11" height="8" rx="1.2"/><path d="M5.8 5V3.7c0-.7.5-1.2 1.2-1.2h2c.7 0 1.2.5 1.2 1.2V5"/>',
  };

  function themeIconSvg(themeKey) {
    const body = THEME_ICONS[themeKey] || THEME_ICONS.corporate_other;
    return `<svg class="theme-icon" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${body}</svg>`;
  }

  function themeBadgeHtml(themeInfo, { iconOnly = false, issuer = "", title = null } = {}) {
    if (iconOnly) {
      return `<span class="badge theme-badge wl-theme-icon-badge ${themeInfo.themeCls}" data-wl-theme-issuer="${escapeHtml(issuer)}" aria-label="${escapeHtml(themeInfo.theme)}">${themeIconSvg(themeInfo.themeKey)}</span>`;
    }
    const overrideNote = themeInfo.hasRecoveryOverride
      ? ` (Issuer Debt-Stack Override; sector default ${themeInfo.sectorRecoveryPct}%)`
      : "";
    const tip = title ?? `Assumed Recovery: ${themeInfo.recoveryPct}%${themeInfo.isSub ? " (Subordinated)" : overrideNote} · LGD ${100 - themeInfo.recoveryPct}%`;
    return `<span class="badge theme-badge ${themeInfo.themeCls}" title="${escapeHtml(tip)}">${themeIconSvg(themeInfo.themeKey)}<span>${escapeHtml(themeInfo.theme)}</span></span>`;
  }

  function creditColorClass(spreadBps, fallbackPd = null) {
    if (spreadBps !== null && spreadBps !== undefined && Number.isFinite(spreadBps)) {
      const tk = classifyTier(spreadBps).tierKey;
      if (tk === "ig") return "credit-ig";
      if (tk === "xo") return "credit-xo";
      if (tk === "hy") return "credit-hy";
      if (tk === "dist") return "credit-dist";
      return "credit-na";
    }
    if (fallbackPd !== null && fallbackPd !== undefined && Number.isFinite(fallbackPd)) {
      if (fallbackPd < 8) return "credit-ig";
      if (fallbackPd < 25) return "credit-xo";
      if (fallbackPd < 55) return "credit-hy";
      return "credit-dist";
    }
    return "credit-na";
  }

  function fmtPdText(val) {
    if (val === null || val === undefined || !Number.isFinite(val)) return "—";
    return val > 0 && val < 0.05 ? "<0.1%" : `${fmtNum(val, 1)}%`;
  }

  function fmtPdCell(val, spreadBps = null) {
    if (val === null || val === undefined || !Number.isFinite(val)) return "—";
    return `<span class="${creditColorClass(spreadBps, val)}">${fmtPdText(val)}</span>`;
  }

  function fmtCompactSpread(val) {
    if (val === null || val === undefined || !Number.isFinite(val)) return "—";
    if (val >= 1000) return `${(val / 1000).toFixed(2)}k`;
    return fmtNum(val, 1);
  }

  function fmtCompactVol(volM, hasCapped) {
    if (!volM || !Number.isFinite(volM) || volM <= 0) return "—";
    const suffix = hasCapped ? "+" : "";
    if (volM >= 1000) return `$${(volM / 1000).toFixed(2)}B${suffix}`;
    return `$${fmtNum(volM, 1)}M${suffix}`;
  }

  const SOURCE_COLORS = {
    direct_bps: "#3b82f6",
    direct_spread: "#10b981",
    clean_price: "#f59e0b",
    ufro_signed: "#06b6d4",
    ufro_unambiguous: "#8b5cf6",
    ufro_anchored: "#ec4899",
    ufro_prior: "#eab308",
    ufro_capped_verified: "#22c55e",
    ufro_ambiguous: "#94a3b8",
    low_confidence_capped: "#f97316",
    ufro_capped_block_outlier: "#ef4444",
    ufro_capped_unanchored: "#64748b",
    bilateral_action: "#a855f7",
    lifecycle_unpriced: "#64748b",
    chum_bucket: "#ec4899",
  };
  const SOURCE_LABELS = {
    direct_bps: "Direct BPS",
    direct_spread: "Direct Spread",
    clean_price: "Clean Price",
    ufro_signed: "UFRO (Signed)",
    ufro_unambiguous: "UFRO (Exact)",
    ufro_anchored: "UFRO (Anchored)",
    ufro_prior: "UFRO (Watchlist)",
    ufro_capped_verified: "UFRO (Cap Verified)",
    ufro_ambiguous: "UFRO (Ambiguous)",
    low_confidence_capped: "Capped (Low Conf <1.5Y)",
    ufro_capped_block_outlier: "Capped (Block Outlier)",
    ufro_capped_unanchored: "Capped (Unanchored)",
    bilateral_action: "Bilateral Action",
    lifecycle_unpriced: "Lifecycle (Unpriced)",
    chum_bucket: "Chum Bucket",
  };
  const UNVERIFIED_CAPPED_UFRO_SOURCES = new Set([
    "low_confidence_capped",
    "ufro_capped_block_outlier",
    "ufro_capped_unanchored",
  ]);
  function isFlaggedCappedUfro(source, isCapped) {
    if (
      source === "ufro_capped_verified" ||
      source === "bilateral_action" ||
      source === "lifecycle_unpriced" ||
      source === "chum_bucket"
    ) return false;
    if (UNVERIFIED_CAPPED_UFRO_SOURCES.has(source)) return true;
    return Boolean(isCapped && String(source || "").startsWith("ufro_"));
  }
  function isBilateralAction(source) {
    return source === "bilateral_action";
  }
  function isLifecycleUnpriced(source) {
    return source === "lifecycle_unpriced";
  }
  function isChumBucket(source) {
    return source === "chum_bucket";
  }
  function isSpreadChartable(source, spread) {
    return (
      spread !== null &&
      spread !== undefined &&
      Number.isFinite(spread) &&
      spread > 0 &&
      !isBilateralAction(source) &&
      !isLifecycleUnpriced(source) &&
      !isChumBucket(source)
    );
  }

  const DATA_FLAG_DEFS = [
    { key: "clean", label: "Clean (No Data Flags)", dotCls: "is-clean", children: [] },
    {
      key: "unpriced",
      label: "Unpriced Prints",
      dotCls: "is-unpriced",
      children: [
        { key: "unpriced:nova", label: "Unpriced Novation" },
        { key: "unpriced:tiny_notional", label: "Tiny / Dummy Notional" },
        { key: "unpriced:zero_fee", label: "Explicit Zero Fee & No Quote" },
        { key: "unpriced:expired", label: "Already Expired" },
        { key: "unpriced:blank_std_cpn", label: "Blank-Fee Std Coupon" },
      ],
    },
    { key: "ambig", label: "Ambiguous UFRO", dotCls: "is-flag", children: [] },
    { key: "capped", label: "Unverified Capped UFRO", dotCls: "is-capped", children: [] },
    {
      key: "bilateral",
      label: "Bilateral Action Type",
      dotCls: "is-bilateral",
      children: [
        { key: "bilateral:modi", label: "Modification (MODI)" },
        { key: "bilateral:term", label: "Termination (TERM)" },
        { key: "bilateral:exer", label: "Exercise (EXER)" },
        { key: "bilateral:revi", label: "Revival (REVI)" },
      ],
    },
    { key: "chum", label: "Chum Bucket", dotCls: "is-chum", children: [] },
  ];
  const DATA_FLAG_SUBFLAG_LABEL_FALLBACK = {};
  for (const def of DATA_FLAG_DEFS) {
    for (const ch of def.children || []) {
      DATA_FLAG_SUBFLAG_LABEL_FALLBACK[ch.key] = ch.label;
    }
  }
  function parseSubflagsStr(sfStr) {
    if (!sfStr || typeof sfStr !== "string") return [];
    const trimmed = sfStr.trim();
    if (!trimmed) return [];
    return trimmed.split(";").map((s) => s.trim()).filter(Boolean);
  }
  function getSubflagLabel(sfKey) {
    const rawMap = state.raw?.meta?.flag_subflag_labels;
    if (rawMap && Object.prototype.hasOwnProperty.call(rawMap, sfKey)) return rawMap[sfKey];
    const rpMap = state.rawPrints?.meta?.flag_subflag_labels;
    if (rpMap && Object.prototype.hasOwnProperty.call(rpMap, sfKey)) return rpMap[sfKey];
    if (Object.prototype.hasOwnProperty.call(DATA_FLAG_SUBFLAG_LABEL_FALLBACK, sfKey)) {
      return DATA_FLAG_SUBFLAG_LABEL_FALLBACK[sfKey];
    }
    const tail = sfKey.includes(":") ? sfKey.slice(sfKey.indexOf(":") + 1) : sfKey;
    return tail
      .replace(/[_-]+/g, " ")
      .replace(/\b\w/g, (m) => m.toUpperCase());
  }
  function inferFallbackSubflags(source, action, eventType) {
    if (source !== "bilateral_action") return [];
    const act = String(action || "").toUpperCase();
    const evt = String(eventType || "").toUpperCase();
    const out = [];
    if (act === "MODI") out.push("bilateral:modi");
    if (act === "TERM" || evt === "TERM") out.push("bilateral:term");
    if (act === "EXER" || evt === "EXER") out.push("bilateral:exer");
    if (act === "REVI") out.push("bilateral:revi");
    return out;
  }
  function getDynamicDataFlagTree() {
    const tree = DATA_FLAG_DEFS.map((d) => ({
      ...d,
      children: (d.children || []).map((c) => ({ ...c, label: getSubflagLabel(c.key) })),
    }));
    const byParent = new Map(tree.map((d) => [d.key, d]));
    const seen = new Set();
    for (const d of tree) {
      for (const c of d.children) seen.add(c.key);
    }
    const scanDict = (arr) => {
      if (!Array.isArray(arr)) return;
      for (const entry of arr) {
        for (const sf of parseSubflagsStr(entry)) {
          if (seen.has(sf)) continue;
          const sep = sf.indexOf(":");
          if (sep <= 0) continue;
          const parentKey = sf.slice(0, sep);
          const parent = byParent.get(parentKey);
          if (!parent) continue;
          parent.children.push({ key: sf, label: getSubflagLabel(sf) });
          seen.add(sf);
        }
      }
    };
    scanDict(state.raw?.subflags);
    scanDict(state.rawPrints?.dicts?.flag_subflags);
    return tree;
  }
  function computeFlagRank(hasAmbig, hasCapped, hasBilat, hasChum, hasUnpriced) {
    return (
      (hasAmbig ? 16 : 0) +
      (hasCapped ? 8 : 0) +
      (hasBilat ? 4 : 0) +
      (hasChum ? 2 : 0) +
      (hasUnpriced ? 1 : 0)
    );
  }
  const DATA_FLAGS_HEADER_TITLE =
    "Flags: Sky=Unpriced Prints · Red=Ambiguous UFRO · Orange=Unverified Capped UFRO · Purple=Bilateral Action · Pink=Chum Bucket";

  function sourceLabel(srcName) {
    return SOURCE_LABELS[srcName] || srcName;
  }

  const SMART_GROUPING_DEFS = [
    { key: "smart:core_ai", label: "Core AI", desc: "Hyperscalers, Neoclouds, Data Centers, Semiconductors, AI Hardware & AI Power IPPs" },
    { key: "smart:bottom_barrel", label: "Bottom Barrel", desc: "Worst 25 issuers by widest latest CDS spread (any duration)" },
    { key: "smart:most_active", label: "Most Active", desc: "Top 25 issuers with most prints over past 30 days" },
    { key: "smart:new_30d", label: "New (30d)", desc: "Any new issuers appearing for the first time in past 30 days" },
  ];
  const QUALITY_GROUPING_DEFS = [
    { key: "quality:ig", tierKey: "ig", label: "IG (< 100 bps)", desc: "Investment Grade issuers" },
    { key: "quality:xo", tierKey: "xo", label: "Crossover (100–350 bps)", desc: "Crossover / BB issuers" },
    { key: "quality:hy", tierKey: "hy", label: "High Yield (350–1,000 bps)", desc: "High Yield issuers" },
    { key: "quality:dist", tierKey: "dist", label: "Distressed (> 1,000 bps)", desc: "Distressed issuers" },
  ];
  const DEFAULT_GROUPINGS = ["smart:core_ai"];

  const PERF_WINDOWS = [
    { key: "1D", label: "1D", days: 1 },
    { key: "1W", label: "1W", days: 7 },
    { key: "2W", label: "2W", days: 14 },
    { key: "1M", label: "1M", days: 30 },
    { key: "3M", label: "3M", days: 90 },
    { key: "6M", label: "6M", days: 180 },
    { key: "YTD", label: "YTD", days: 0 },
    { key: "1Y", label: "1Y", days: 365 },
    { key: "ALL", label: "All", days: -1 },
  ];
  const PERF_WINDOW_MAP = new Map(PERF_WINDOWS.map((w) => [w.key, w]));
  const PERF_UNITS = [
    { key: "%", label: "%" },
    { key: "bps", label: "bps" },
  ];
  const PERF_PRESETS = [
    { tenor: "5Y", window: "1M", unit: "%" },
    { tenor: "5Y", window: "1W", unit: "bps" },
    { tenor: "5Y", window: "3M", unit: "%" },
    { tenor: "5Y", window: "1D", unit: "bps" },
    { tenor: "1Y", window: "1M", unit: "bps" },
    { tenor: "3Y", window: "1M", unit: "%" },
    { tenor: "5Y", window: "6M", unit: "%" },
    { tenor: "5Y", window: "1Y", unit: "%" },
  ];
  const TRASH_SVG = `<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 4h11M6 4V2.75A.75.75 0 0 1 6.75 2h2.5a.75.75 0 0 1 .75.75V4M12.5 4l-.6 9.1a1.2 1.2 0 0 1-1.2 1.15H5.3a1.2 1.2 0 0 1-1.2-1.15L3.5 4M6.5 7v4.2M9.5 7v4.2"/></svg>`;

  function formatPerfLabel(p) {
    const wLabel = PERF_WINDOW_MAP.get(p.window)?.label || p.window;
    return `${p.tenor} ${wLabel} (${p.unit})`;
  }

  function normalizePerfCol(obj, fallbackId) {
    if (!obj || typeof obj !== "object") return null;
    const tenor = TENOR_ORDER.includes(obj.tenor) ? obj.tenor : "5Y";
    const windowKey = PERF_WINDOW_MAP.has(obj.window) ? obj.window : "1M";
    const unit = obj.unit === "bps" ? "bps" : "%";
    const id = typeof obj.id === "string" && obj.id ? obj.id : fallbackId;
    return { id, tenor, window: windowKey, unit };
  }

  function loadPerfCols(storageKey, defaults) {
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey) || "null");
      if (Array.isArray(saved)) {
        return saved
          .map((item, i) => normalizePerfCol(item, `perf_${i}_${Date.now()}`))
          .filter(Boolean);
      }
    } catch (_) {
      // Fallback to defaults
    }
    return defaults.map((d) => ({ ...d }));
  }

  function savePerfCols(storageKey, arr) {
    try {
      localStorage.setItem(storageKey, JSON.stringify(arr));
    } catch (_) {
      // Ignore quota errors
    }
  }

  function computePerfMetric(row, perfCol) {
    if (!row || !perfCol) return null;
    const series = row._tenorSeries?.[perfCol.tenor];
    if (!series || !series.dates || series.dates.length < 2) return null;
    const { dates, medians } = series;
    const lastIdx = dates.length - 1;
    const latestMed = medians[lastIdx];
    const latestDate = dates[lastIdx];
    if (!Number.isFinite(latestMed)) return null;

    let baseIdx = -1;
    const winKey = perfCol.window;
    if (winKey === "1D") {
      baseIdx = lastIdx - 1;
    } else if (winKey === "ALL") {
      baseIdx = 0;
    } else if (winKey === "YTD") {
      const targetMs = Date.UTC(Number(latestDate.slice(0, 4)), 0, 1);
      const minMs = targetMs - 30 * 86400000;
      const maxMs = targetMs + 21 * 86400000;
      let bestDiff = Infinity;
      for (let i = 0; i < lastIdx; i++) {
        const dMs = Date.parse(`${dates[i]}T00:00:00Z`);
        if (dMs < minMs || dMs > maxMs) continue;
        const diff = Math.abs(dMs - targetMs);
        if (diff < bestDiff || (diff === bestDiff && dMs <= targetMs)) {
          bestDiff = diff;
          baseIdx = i;
        }
      }
    } else {
      const wDef = PERF_WINDOW_MAP.get(winKey);
      const days = wDef?.days || 30;
      const latestMs = Date.parse(`${latestDate}T00:00:00Z`);
      const targetMs = latestMs - days * 86400000;
      const maxBefore = Math.max(14, Math.round(days * 0.4)) * 86400000;
      const maxAfter = Math.max(2, Math.min(21, Math.round(days * 0.15))) * 86400000;
      let bestDiff = Infinity;
      for (let i = 0; i < lastIdx; i++) {
        const dMs = Date.parse(`${dates[i]}T00:00:00Z`);
        if (dMs < targetMs - maxBefore || dMs > targetMs + maxAfter) continue;
        const diff = Math.abs(dMs - targetMs);
        if (diff < bestDiff || (diff === bestDiff && dMs <= targetMs)) {
          bestDiff = diff;
          baseIdx = i;
        }
      }
    }

    if (baseIdx < 0 || baseIdx >= lastIdx) return null;
    const baseMed = medians[baseIdx];
    if (!Number.isFinite(baseMed)) return null;
    const deltaBps = latestMed - baseMed;
    const pctChg = baseMed > 0 ? ((latestMed - baseMed) / baseMed) * 100 : null;
    const value = perfCol.unit === "%" ? pctChg : deltaBps;
    if (value === null || !Number.isFinite(value)) return null;
    return { value, deltaBps, pctChg, baseMed, latestMed, baseDate: dates[baseIdx], latestDate };
  }

  function renderPerfCellHtml(row, perfCol) {
    const m = computePerfMetric(row, perfCol);
    if (!m) return `<td class="num">—</td>`;
    const isPct = perfCol.unit === "%";
    const eps = 0.05;
    const chgCls = m.value > eps ? "delta-up" : m.value < -eps ? "delta-down" : "delta-flat";
    const sign = m.value >= 0 ? "+" : "";
    const txt = isPct ? `${sign}${fmtNum(m.value, 1)}%` : `${sign}${fmtNum(m.value, 1)}`;
    const pctTip = m.pctChg !== null && Number.isFinite(m.pctChg) ? ` (${m.pctChg >= 0 ? "+" : ""}${fmtNum(m.pctChg, 1)}%)` : "";
    const tip = `${formatPerfLabel(perfCol)}: ${m.baseDate} (${fmtNum(m.baseMed, 1)} bps) → ${m.latestDate} (${fmtNum(m.latestMed, 1)} bps) · ${m.deltaBps >= 0 ? "+" : ""}${fmtNum(m.deltaBps, 1)} bps${pctTip}`;
    return `<td class="num"><span class="card-delta ${chgCls}" title="${escapeHtml(tip)}">${escapeHtml(txt)}</span></td>`;
  }

  const PRINT_LOOKBACK_WINDOWS = [
    { key: "1D", label: "1D", days: 0 },
    { key: "7D", label: "7D", days: 7 },
    { key: "14D", label: "14D", days: 14 },
    { key: "30D", label: "30D", days: 30 },
    { key: "60D", label: "60D", days: 60 },
    { key: "90D", label: "90D", days: 90 },
    { key: "180D", label: "180D", days: 180 },
    { key: "YTD", label: "YTD", days: -2 },
    { key: "1Y", label: "1Y", days: 365 },
  ];
  const PRINT_LOOKBACK_MAP = new Map(PRINT_LOOKBACK_WINDOWS.map((w) => [w.key, w]));
  const PRINT_COL_PRESETS = [
    { window: "30D", tenor: "ALL" },
    { window: "7D", tenor: "ALL" },
    { window: "90D", tenor: "ALL" },
    { window: "1D", tenor: "ALL" },
    { window: "30D", tenor: "5Y" },
    { window: "14D", tenor: "ALL" },
    { window: "1Y", tenor: "ALL" },
  ];

  function getDatasetMaxDate() {
    return (
      (state.raw?.dates && state.raw.dates.length
        ? state.raw.dates[state.raw.dates.length - 1]
        : state.raw?.meta?.max_date || "") || ""
    );
  }

  function getPrintsWindowCutoff(windowKey) {
    if (!windowKey || !PRINT_LOOKBACK_MAP.has(windowKey)) return "";
    const maxDate = getDatasetMaxDate();
    if (!maxDate) return "";
    if (windowKey === "1D") return maxDate;
    if (windowKey === "YTD") return `${maxDate.slice(0, 4)}-01-01`;
    const days = PRINT_LOOKBACK_MAP.get(windowKey)?.days || 30;
    return new Date(Date.parse(`${maxDate}T00:00:00Z`) - days * 86400000).toISOString().slice(0, 10);
  }

  function formatPrintColLabel(p) {
    const wLabel = PRINT_LOOKBACK_MAP.get(p.window)?.label || p.window;
    if (!p.tenor || p.tenor === "ALL") return `Prints (${wLabel})`;
    return `${p.tenor} Prints (${wLabel})`;
  }

  function normalizePrintCol(obj, fallbackId) {
    if (!obj || typeof obj !== "object") return null;
    const windowKey = PRINT_LOOKBACK_MAP.has(obj.window) ? obj.window : "30D";
    const tenor = obj.tenor && TENOR_ORDER.includes(obj.tenor) ? obj.tenor : "ALL";
    const id = typeof obj.id === "string" && obj.id ? obj.id : fallbackId;
    return { id, window: windowKey, tenor };
  }

  function loadPrintCols(storageKey, defaults) {
    try {
      const saved = JSON.parse(localStorage.getItem(storageKey) || "null");
      if (Array.isArray(saved)) {
        return saved
          .map((item, i) => normalizePrintCol(item, `prints_${i}_${Date.now()}`))
          .filter(Boolean);
      }
    } catch (_) {
      // Fallback to defaults
    }
    return defaults.map((d) => ({ ...d }));
  }

  function savePrintCols(storageKey, arr) {
    try {
      localStorage.setItem(storageKey, JSON.stringify(arr));
    } catch (_) {
      // Ignore quota errors
    }
  }

  function countPrintsInWindow(row, windowKey, tenor = "ALL") {
    if (!row) return 0;
    const isSpecificTenor = Boolean(tenor && tenor !== "ALL");
    if (!windowKey) {
      if (!isSpecificTenor) return row.total_prints || 0;
      const srcAll = row._tenorPrintDays?.[tenor];
      if (!srcAll || !srcAll.counts || !srcAll.counts.length) return 0;
      let total = 0;
      for (let i = 0; i < srcAll.counts.length; i++) total += srcAll.counts[i];
      return total;
    }
    const cutoff = getPrintsWindowCutoff(windowKey);
    const src = isSpecificTenor ? row._tenorPrintDays?.[tenor] : row._printDays;
    if (!src || !src.dates || !src.dates.length) return 0;
    let total = 0;
    for (let i = 0; i < src.dates.length; i++) {
      if (!cutoff || src.dates[i] >= cutoff) total += src.counts[i];
    }
    return total;
  }

  function renderPrintCellHtml(row, printCol) {
    const cnt = countPrintsInWindow(row, printCol.window, printCol.tenor);
    const cutoff = getPrintsWindowCutoff(printCol.window);
    const rangeTxt = printCol.window === "1D" ? `on ${cutoff || "latest day"}` : `since ${cutoff || "start"}`;
    const tenTxt = printCol.tenor && printCol.tenor !== "ALL" ? printCol.tenor : "All Tenors";
    const tip = `${formatPrintColLabel(printCol)}: ${cnt.toLocaleString()} ${cnt === 1 ? "print" : "prints"} ${rangeTxt} (${tenTxt})`;
    const inner = cnt === 0 ? `<span class="text-muted">0</span>` : cnt.toLocaleString();
    return `<td class="num" title="${escapeHtml(tip)}">${inner}</td>`;
  }

  function renderPerfThHtml(c, target, arrow) {
    return `<span class="perf-th-wrap"><span>${escapeHtml(c.label)}${arrow}</span><button type="button" class="perf-th-edit-btn" data-custom-edit-kind="perf" data-perf-edit-target="${escapeHtml(target)}" data-perf-edit-id="${escapeHtml(c.perf.id)}" title="Customize ${escapeHtml(c.label)}" aria-label="Customize ${escapeHtml(c.label)}">▾</button></span>`;
  }

  function renderPrintThHtml(c, target, arrow) {
    return `<span class="perf-th-wrap"><span>${escapeHtml(c.label)}${arrow}</span><button type="button" class="perf-th-edit-btn" data-custom-edit-kind="prints" data-perf-edit-target="${escapeHtml(target)}" data-perf-edit-id="${escapeHtml(c.printCol.id)}" title="Customize ${escapeHtml(c.label)}" aria-label="Customize ${escapeHtml(c.label)}">▾</button></span>`;
  }

  function renderPerfCardHtml(p, target) {
    const tenorOpts = TENOR_ORDER.map(
      (t) => `<option value="${escapeHtml(t)}"${p.tenor === t ? " selected" : ""}>${escapeHtml(t)}</option>`
    ).join("");
    const winOpts = PERF_WINDOWS.map(
      (w) => `<option value="${escapeHtml(w.key)}"${p.window === w.key ? " selected" : ""}>${escapeHtml(w.label)}</option>`
    ).join("");
    const unitOpts = PERF_UNITS.map(
      (u) => `<option value="${escapeHtml(u.key)}"${p.unit === u.key ? " selected" : ""}>${escapeHtml(u.label)}</option>`
    ).join("");
    return `<div class="perf-card" data-perf-card="${escapeHtml(p.id)}" data-perf-target="${escapeHtml(target)}">
      <div class="perf-card-top">
        <span class="perf-card-title-wrap">
          <span class="perf-card-title">Performance</span>
          <span class="perf-help-icon" title="Change in daily median spread for the selected Maturity over the selected lookback Window, expressed in % or bps. Red = wider (higher credit risk), Green = tighter.">?</span>
        </span>
        <button type="button" class="perf-delete-btn" data-perf-del="${escapeHtml(p.id)}" data-perf-target="${escapeHtml(target)}" title="Remove Performance column" aria-label="Remove ${escapeHtml(formatPerfLabel(p))}">${TRASH_SVG}</button>
      </div>
      <div class="perf-card-params">
        <select class="perf-param-select" data-perf-field="tenor" data-perf-id="${escapeHtml(p.id)}" data-perf-target="${escapeHtml(target)}" aria-label="Maturity">${tenorOpts}</select>
        <select class="perf-param-select" data-perf-field="window" data-perf-id="${escapeHtml(p.id)}" data-perf-target="${escapeHtml(target)}" aria-label="Performance window">${winOpts}</select>
        <select class="perf-param-select" data-perf-field="unit" data-perf-id="${escapeHtml(p.id)}" data-perf-target="${escapeHtml(target)}" aria-label="Units">${unitOpts}</select>
      </div>
    </div>`;
  }

  function renderPrintColCardHtml(p, target) {
    const winOpts = PRINT_LOOKBACK_WINDOWS.map(
      (w) => `<option value="${escapeHtml(w.key)}"${p.window === w.key ? " selected" : ""}>${escapeHtml(w.label)}</option>`
    ).join("");
    const tenorOpts = [
      `<option value="ALL"${!p.tenor || p.tenor === "ALL" ? " selected" : ""}>All Tenors</option>`,
      ...TENOR_ORDER.map(
        (t) => `<option value="${escapeHtml(t)}"${p.tenor === t ? " selected" : ""}>${escapeHtml(t)}</option>`
      ),
    ].join("");
    return `<div class="perf-card" data-print-card="${escapeHtml(p.id)}" data-print-target="${escapeHtml(target)}">
      <div class="perf-card-top">
        <span class="perf-card-title-wrap">
          <span class="perf-card-title">Prints</span>
          <span class="perf-help-icon" title="Count of prints within the selected Lookback Window (anchored to the latest dataset date), optionally filtered to a specific Maturity.">?</span>
        </span>
        <button type="button" class="perf-delete-btn" data-print-del="${escapeHtml(p.id)}" data-print-target="${escapeHtml(target)}" title="Remove Prints column" aria-label="Remove ${escapeHtml(formatPrintColLabel(p))}">${TRASH_SVG}</button>
      </div>
      <div class="perf-card-params">
        <select class="perf-param-select" data-print-field="window" data-print-id="${escapeHtml(p.id)}" data-print-target="${escapeHtml(target)}" aria-label="Lookback window">${winOpts}</select>
        <select class="perf-param-select" data-print-field="tenor" data-print-id="${escapeHtml(p.id)}" data-print-target="${escapeHtml(target)}" aria-label="Maturity filter">${tenorOpts}</select>
      </div>
    </div>`;
  }

  function renderCustomColsSectionHtml(perfCols, printCols, target) {
    const cards = [
      ...perfCols.map((p) => renderPerfCardHtml(p, target)),
      ...printCols.map((p) => renderPrintColCardHtml(p, target)),
    ];
    const cardsHtml = cards.length
      ? cards.join("")
      : `<div class="perf-empty-hint">No custom columns added.</div>`;
    return `<div class="perf-section">
      <div class="perf-section-head">
        <div class="groupings-category">Custom Columns</div>
        <div class="perf-add-group">
          <button type="button" class="perf-add-btn" data-perf-add="${escapeHtml(target)}">+ Performance</button>
          <button type="button" class="perf-add-btn" data-print-add="${escapeHtml(target)}">+ Prints</button>
        </div>
      </div>
      ${cardsHtml}
    </div>`;
  }

  const WL_COLS_KEY = "dtcc_wl_cols_v4";
  const WL_METRIC_MODE_KEY = "dtcc_wl_metric_mode";
  const WL_PERF_COLS_KEY = "dtcc_wl_perf_cols_v1";
  const WL_DEFAULT_PERF_COLS = [];
  const WL_PRINT_COLS_KEY = "dtcc_wl_print_cols_v1";
  const WL_DEFAULT_PRINT_COLS = [];
  const WL_DEFAULT_COLS = ["theme", ...LIQUID_TENORS, "volumeM", "total_prints"];
  const WL_COL_GROUPS = [
    {
      label: "Core Columns",
      cols: [
        { key: "theme", label: "Theme", num: false, kind: "theme", cls: "wl-theme-col" },
        ...TENOR_ORDER.map((t) => ({ key: t, label: t, num: true, kind: "tenor_spread", tenor: t })),
        { key: "volumeM", label: "Volume ($)", num: true, kind: "vol", title: "Cumulative notional volume converted to USD" },
        { key: "total_prints", label: "Prints", num: true, kind: "int" },
      ],
    },
    {
      label: "Other Database Columns",
      cols: [
        { key: "tierRank", label: "Quality", num: false, kind: "tier" },
        { key: "recoveryPct", label: "Rec %", num: true, kind: "rec" },
        ...TENOR_ORDER.map((t) => ({ key: `pd_${t}`, label: `${t} Def %`, num: true, kind: "pd" })),
        { key: "primary_source", label: "Primary Source", num: false, kind: "text" },
        { key: "last_trade_ts", label: "Last Trade", num: false, kind: "date" },
      ],
    },
  ];
  const WL_COL_DEFS = WL_COL_GROUPS.flatMap((g) => g.cols);
  const WL_VALID_COL_KEYS = new Set(WL_COL_DEFS.map((c) => c.key));

  const DB_SUM_COLS_KEY = "dtcc_db_sum_cols_v1";
  const DB_METRIC_MODE_KEY = "dtcc_db_metric_mode";
  const DB_PERF_COLS_KEY = "dtcc_db_perf_cols_v1";
  const DB_DEFAULT_PERF_COLS = [
    { id: "perf_db_5y_1d_bps", tenor: "5Y", window: "1D", unit: "bps" },
  ];
  const DB_PRINT_COLS_KEY = "dtcc_db_print_cols_v1";
  const DB_DEFAULT_PRINT_COLS = [];
  const DB_SUM_COL_GROUPS = [
    {
      label: "Core Summary",
      cols: [
        { key: "theme", label: "Theme", num: false, kind: "theme" },
        { key: "ufroFlagRank", label: "Data Flags", num: false, cls: "ufro-flags-col", kind: "flags", title: DATA_FLAGS_HEADER_TITLE },
        { key: "tierRank", label: "Quality", num: false, kind: "tier" },
        { key: "volumeM", label: "Volume ($M)", num: true, kind: "vol", title: "Cumulative notional volume converted to USD ($M)" },
        { key: "total_prints", label: "Prints", num: true, kind: "int" },
        { key: "primary_source", label: "Primary Source", num: false, kind: "text" },
        { key: "last_trade_ts", label: "Last Trade", num: false, kind: "date" },
      ],
    },
    {
      label: "Spread Tenors",
      cols: TENOR_ORDER.map((t) => ({ key: t, label: `${t} bps`, num: true, kind: "spread", tenor: t })),
    },
    {
      label: "Default Probabilities",
      cols: [
        { key: "recoveryPct", label: "Rec %", num: true, cls: "rec-col", kind: "rec" },
        ...TENOR_ORDER.map((t) => ({ key: `pd_${t}`, label: `${t} Def %`, num: true, cls: "pd-col", kind: "pd", tenor: t })),
      ],
    },
  ];
  const DB_SUM_COL_DEFS = DB_SUM_COL_GROUPS.flatMap((g) => g.cols);
  const DB_SUM_VALID_COL_KEYS = new Set(DB_SUM_COL_DEFS.map((c) => c.key));
  const DB_SUM_DEFAULT_COLS = DB_SUM_COL_DEFS.map((c) => c.key);

  function loadWatchlistCols() {
    try {
      const saved = JSON.parse(localStorage.getItem(WL_COLS_KEY) || "null");
      if (Array.isArray(saved)) {
        const filtered = saved.filter((k) => WL_VALID_COL_KEYS.has(k));
        if (filtered.length || saved.length === 0) return new Set(filtered);
      }
    } catch (_) {
      // Fallback to defaults if localStorage is unavailable or malformed
    }
    return new Set(WL_DEFAULT_COLS);
  }

  function saveWatchlistCols() {
    try {
      localStorage.setItem(WL_COLS_KEY, JSON.stringify([...state.wlCols]));
    } catch (_) {
      // Ignore storage quota errors
    }
  }

  function loadDbSumCols() {
    try {
      const saved = JSON.parse(localStorage.getItem(DB_SUM_COLS_KEY) || "null");
      if (Array.isArray(saved)) {
        const filtered = saved.filter((k) => DB_SUM_VALID_COL_KEYS.has(k));
        if (filtered.length || saved.length === 0) return new Set(filtered);
      }
    } catch (_) {
      // Fallback to defaults
    }
    return new Set(DB_SUM_DEFAULT_COLS);
  }

  function saveDbSumCols() {
    try {
      localStorage.setItem(DB_SUM_COLS_KEY, JSON.stringify([...state.dbSumCols]));
    } catch (_) {
      // Ignore storage quota errors
    }
  }

  function loadWlMetricMode() {
    try {
      const v = localStorage.getItem(WL_METRIC_MODE_KEY);
      if (v === "spread" || v === "pd" || v === "both") return v;
    } catch (_) {
      // Ignore storage errors
    }
    return "pd";
  }

  function saveWlMetricMode() {
    try {
      localStorage.setItem(WL_METRIC_MODE_KEY, state.wlMetricMode);
    } catch (_) {
      // Ignore storage quota errors
    }
  }

  function syncWlMetricSegUi() {
    document.querySelectorAll("#wlMetricSeg .tv-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.wlMetric === state.wlMetricMode);
    });
  }

  function loadDbMetricMode() {
    try {
      const v = localStorage.getItem(DB_METRIC_MODE_KEY);
      if (v === "spread" || v === "pd" || v === "both") return v;
    } catch (_) {
      // Ignore storage errors
    }
    return "both";
  }

  function saveDbMetricMode() {
    try {
      localStorage.setItem(DB_METRIC_MODE_KEY, state.dbMetricMode);
    } catch (_) {
      // Ignore storage quota errors
    }
  }

  function syncDbMetricSegUi() {
    document.querySelectorAll("#dbMetricSeg .tv-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.dbMetric === state.dbMetricMode);
    });
  }

  function getPerfColsForTarget(target) {
    return target === "wl" ? state.wlPerfCols : state.dbPerfCols;
  }

  function getPerfSortVal(row, sortKey, target) {
    if (!row || !sortKey || !sortKey.startsWith("perf:")) return undefined;
    const id = sortKey.slice(5);
    const p = getPerfColsForTarget(target).find((x) => x.id === id);
    if (!p) return null;
    const m = computePerfMetric(row, p);
    return m ? m.value : null;
  }

  function getPrintColsForTarget(target) {
    return target === "wl" ? state.wlPrintCols : state.dbPrintCols;
  }

  function getPrintSortVal(row, sortKey, target) {
    if (!row || !sortKey || !sortKey.startsWith("prints:")) return undefined;
    const id = sortKey.slice(7);
    const p = getPrintColsForTarget(target).find((x) => x.id === id);
    if (!p) return 0;
    return countPrintsInWindow(row, p.window, p.tenor);
  }

  const state = {
    raw: null,
    rows: [],
    cleanRows: [],
    allAvailable: [],
    top10Worst: new Set(),
    selectedGroupings: new Set(DEFAULT_GROUPINGS),
    manualAdded: new Set(),
    manualRemoved: new Set(),
    groupingSets: new Map(),
    groupingsOpen: false,
    wlCols: loadWatchlistCols(),
    wlMetricMode: loadWlMetricMode(),
    wlPerfCols: loadPerfCols(WL_PERF_COLS_KEY, WL_DEFAULT_PERF_COLS),
    wlPrintCols: loadPrintCols(WL_PRINT_COLS_KEY, WL_DEFAULT_PRINT_COLS),
    wlSort: { col: "5Y", asc: false },
    wlColsOpen: false,
    dbSumCols: loadDbSumCols(),
    dbPerfCols: loadPerfCols(DB_PERF_COLS_KEY, DB_DEFAULT_PERF_COLS),
    dbPrintCols: loadPrintCols(DB_PRINT_COLS_KEY, DB_DEFAULT_PRINT_COLS),
    dbSumColsOpen: false,
    perfPopover: null,
    selectedIssuers: new Set(),
    activeTab: "trends",
    theme: localStorage.getItem("dtcc_theme") || "dark",
    tableSort: { col: "5Y", asc: false },
    tableRows: [],
    tableTenors: [],
    dbAllRows: [],
    dbRowByIssuer: new Map(),
    wlRowByIssuer: new Map(),
    dbGroupingSets: new Map(),
    dbMulti: {
      groupings: new Set(),
      quality: new Set(),
      tenor: new Set(),
      source: new Set(),
      ufroFlags: new Set(["clean"]),
    },
    dbOpenMenu: null,
    dbExpandedFlagParents: new Set(),
    dbMetricMode: loadDbMetricMode(),
    dbFiltersOpen: !window.matchMedia("(max-width: 960px)").matches,
    dbFiltersUserToggled: false,
    dbFilteredRows: [],
    dbTenors: [],
    dbSort: { col: "5Y", asc: false },
    dbPage: 1,
    dbMode: "summary",
    rawPrints: null,
    rawPrintsLoading: false,
    rawPrintsPromise: null,
    dbRawIndices: [],
    dbRawSort: { col: "exec_ts", asc: false },
    dbGroupMode: "none",
    dbCollapsedGroups: new Set(),
    rawVisibleCols: null,
    rawColsOpen: false,
    sidebarCollapsed: localStorage.getItem("dtcc_sidebar_collapsed") === "1",
    sparkCards: [],
    tv: {
      mode: "single",
      focusIssuer: "",
      tenor: "5Y",
      tenors: new Set(["5Y"]),
      range: "ALL",
      style: "candles",
      metric: "spread",
      singleScale: "normal",
      compareScale: "log",
      ma5: true,
      ma20: false,
      showVol: true,
      hiddenIssuers: new Set(),
      hiddenSources: new Set(),
    },
  };

  const TV_RANGE_DAYS = {
    "1D": 1,
    "1W": 7,
    "1M": 30,
    "3M": 90,
    "6M": 180,
    "1Y": 365,
    "3Y": 1095,
    "ALL": 0,
  };

  const TV_PALETTE = [
    "#3b82f6", "#f43f5e", "#10b981", "#f59e0b",
    "#8b5cf6", "#06b6d4", "#ec4899", "#84cc16",
    "#f97316", "#14b8a6", "#6366f1", "#eab308",
    "#38bdf8", "#a855f7", "#22c55e", "#fb7185",
  ];
  const TV_TENOR_COLORS = {
    "6M": "#94a3b8",
    "1Y": "#38bdf8",
    "2Y": "#2dd4bf",
    "3Y": "#a78bfa",
    "4Y": "#818cf8",
    "5Y": "#3b82f6",
    "7Y": "#fbbf24",
    "10Y": "#f472b6",
    ">10Y": "#fb7185",
  };
  let tvMainChart = null;
  let tvTapeChart = null;
  let tvLastBarCount = 0;

  const el = (id) => document.getElementById(id);

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function median(arr) {
    if (!arr.length) return NaN;
    const sorted = [...arr].sort((a, b) => a - b);
    const mid = Math.floor(sorted.length / 2);
    return sorted.length % 2 === 0 ? (sorted[mid - 1] + sorted[mid]) / 2 : sorted[mid];
  }

  function fmtNum(v, decimals = 1) {
    if (v === null || v === undefined || !Number.isFinite(v)) return "—";
    return v.toLocaleString("en-US", {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    });
  }

  const MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

  function fmtShortDate(isoDate) {
    if (!isoDate || typeof isoDate !== "string") return "";
    const parts = isoDate.split("-");
    if (parts.length !== 3) return isoDate;
    const mIdx = Number(parts[1]) - 1;
    const day = Number(parts[2]);
    return `${MONTH_NAMES[mIdx] || parts[1]} ${day}`;
  }

  function getLocalTzAbbr(date) {
    try {
      const parts = new Intl.DateTimeFormat("en-US", { timeZoneName: "short" }).formatToParts(date);
      const tzPart = parts.find((p) => p.type === "timeZoneName");
      if (tzPart && tzPart.value) return tzPart.value;
    } catch (_) {
      // Fallback below
    }
    const offsetMin = -date.getTimezoneOffset();
    const sign = offsetMin >= 0 ? "+" : "-";
    const absMin = Math.abs(offsetMin);
    const hrs = Math.floor(absMin / 60);
    const mins = absMin % 60;
    return mins === 0 ? `GMT${sign}${hrs}` : `GMT${sign}${hrs}:${String(mins).padStart(2, "0")}`;
  }

  function fmtLocalClock(date, withSeconds = false) {
    const h24 = date.getHours();
    const period = h24 >= 12 ? "PM" : "AM";
    const h12 = h24 % 12 || 12;
    const mm = String(date.getMinutes()).padStart(2, "0");
    if (withSeconds) {
      const ss = String(date.getSeconds()).padStart(2, "0");
      return `${h12}:${mm}:${ss} ${period}`;
    }
    return `${h12}:${mm} ${period}`;
  }

  function fmtLocalDateTime(tsSec, { withYear = false, withSeconds = false, withTz = false } = {}) {
    if (!Number.isFinite(tsSec)) return "N/A";
    const d = new Date(tsSec * 1000);
    const mon = MONTH_NAMES[d.getMonth()];
    const day = d.getDate();
    const clock = fmtLocalClock(d, withSeconds);
    const tzSuffix = withTz ? ` ${getLocalTzAbbr(d)}` : "";
    if (withYear) {
      return `${mon} ${day}, ${d.getFullYear()}, ${clock}${tzSuffix}`;
    }
    return `${mon} ${day}, ${clock}${tzSuffix}`;
  }

  function fmtLocalIso(isoStr, opts = { withYear: true, withSeconds: true, withTz: true }) {
    if (!isoStr || typeof isoStr !== "string") return "";
    const ms = Date.parse(isoStr);
    if (!Number.isFinite(ms)) return isoStr;
    return fmtLocalDateTime(ms / 1000, opts);
  }

  function fmtBusinessDate(time) {
    if (typeof time === "string") {
      const parts = time.split("-");
      if (parts.length === 3) {
        const mIdx = Number(parts[1]) - 1;
        return `${MONTH_NAMES[mIdx] || parts[1]} ${Number(parts[2])}, ${parts[0]}`;
      }
      return time;
    }
    if (time && typeof time === "object" && Number.isFinite(time.year) && Number.isFinite(time.month) && Number.isFinite(time.day)) {
      return `${MONTH_NAMES[time.month - 1] || time.month} ${time.day}, ${time.year}`;
    }
    return String(time ?? "");
  }

  function applyTheme(theme) {
    state.theme = theme;
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("dtcc_theme", theme);
    el("themeToggle").textContent = theme === "dark" ? "☀️" : "🌙";
    if (state.raw) renderActiveView();
  }

  function getFilters() {
    const rawCap = (el("outlierCap").value || "").trim();
    const parsedCap = rawCap === "" ? Infinity : Number(rawCap);
    return {
      outlierCap: Number.isFinite(parsedCap) && parsedCap > 0 ? parsedCap : Infinity,
      hideAmbiguous: el("hideAmbiguous").checked,
      hideCappedUfro: el("hideCappedUfro").checked,
      hideBilateral: el("hideBilateral") ? el("hideBilateral").checked : true,
      hideChumBucket: el("hideChumBucket") ? el("hideChumBucket").checked : true,
      minPrintsTop10: Math.max(1, Number(el("minPrintsTop10").value) || 2),
    };
  }

  function updateFilterSettingsIndicator(f) {
    const isCustom =
      state.wlMetricMode !== "pd" ||
      f.outlierCap !== 50000 ||
      !f.hideAmbiguous ||
      !f.hideCappedUfro ||
      !f.hideBilateral ||
      !f.hideChumBucket ||
      f.minPrintsTop10 !== 2;
    for (const id of ["filterSettingsBtn", "sidebarRailSettingsBtn"]) {
      const btn = el(id);
      if (btn) btn.classList.toggle("has-custom", isCustom);
    }
  }

  function applySidebarCollapsed(collapsed) {
    state.sidebarCollapsed = Boolean(collapsed);
    const layout = el("appLayout");
    if (layout) layout.classList.toggle("sidebar-collapsed", state.sidebarCollapsed);
    try {
      localStorage.setItem("dtcc_sidebar_collapsed", state.sidebarCollapsed ? "1" : "0");
    } catch (_) {
      // Ignore storage quota errors
    }
    if (state.sidebarCollapsed) {
      el("wlSpreadTooltip")?.classList.add("hidden");
      state.groupingsOpen = false;
      state.wlColsOpen = false;
      el("groupingsMenu")?.classList.add("hidden");
      el("groupingsTrigger")?.setAttribute("aria-expanded", "false");
      el("wlColsMenu")?.classList.add("hidden");
      el("wlColsBtn")?.setAttribute("aria-expanded", "false");
      el("perfEditPopover")?.classList.add("hidden");
      state.perfPopover = null;
    }
  }

  function addManualIssuer(iss) {
    if (!iss) return;
    state.manualRemoved.delete(iss);
    state.manualAdded.add(iss);
  }

  function removeManualIssuer(iss) {
    if (!iss) return;
    state.manualAdded.delete(iss);
    state.manualRemoved.add(iss);
  }

  function getGroupingLabel(key) {
    const smart = SMART_GROUPING_DEFS.find((d) => d.key === key);
    if (smart) return smart.label;
    const qual = QUALITY_GROUPING_DEFS.find((d) => d.key === key);
    if (qual) return qual.label;
    if (key.startsWith("theme:")) {
      const tk = key.slice(6);
      const tDef = [...THEME_DEFS, THEME_DEFAULT].find((d) => d.key === tk);
      if (tDef) return tDef.label;
    }
    return key;
  }

  function unpackDataset(raw) {
    const { issuers, dates, cols, meta } = raw;
    const reportDates = Array.isArray(raw.report_dates) ? raw.report_dates : [];
    const rdCol = cols.rd;
    const tenors = meta.tenors || TENOR_ORDER;
    const sources = meta.sources || [];
    const n = cols.s.length;
    const rows = new Array(n);

    const pufCol = Array.isArray(cols.puf) ? cols.puf : null;
    const erCol = Array.isArray(cols.er) ? cols.er : null;
    const ecCol = Array.isArray(cols.ec) ? cols.ec : null;
    const subflagsDict = Array.isArray(raw.subflags) ? raw.subflags : [];
    const sfCol = Array.isArray(cols.sf) ? cols.sf : null;
    const parsedSfCache = subflagsDict.map((s) => parseSubflagsStr(s));

    for (let k = 0; k < n; k++) {
      const tIdx = cols.t[k];
      const dStr = dates[cols.d[k]];
      const rDate =
        rdCol && rdCol[k] >= 0 && rdCol[k] < reportDates.length
          ? reportDates[rdCol[k]]
          : dStr;
      const sfIdx = sfCol ? sfCol[k] : -1;
      const sfStr = sfIdx >= 0 && sfIdx < subflagsDict.length ? subflagsDict[sfIdx] : "";
      const sfArr = sfIdx >= 0 && sfIdx < parsedSfCache.length ? parsedSfCache[sfIdx] : [];
      rows[k] = {
        issuer: issuers[cols.i[k]],
        date: dStr,
        reportDate: rDate,
        ts: cols.ts[k],
        tenor: tIdx >= 0 && tIdx < tenors.length ? tenors[tIdx] : "Other",
        spread: cols.s[k],
        notionalM: cols.n[k],
        coupon: cols.c[k],
        puf: pufCol ? pufCol[k] : null,
        effRec: erCol ? erCol[k] : null,
        effCoupon: ecCol ? ecCol[k] : null,
        source: sources[cols.src[k]] || "unknown",
        subflagsStr: sfStr,
        subflags: sfArr,
        isCapped: cols.cap[k] === 1,
      };
    }

    state.raw = raw;
    state.rows = rows;
    state.dbAllRows = [];
    state.dbRowByIssuer = new Map();
    state.wlRowByIssuer = new Map();
    buildDbGroupingSets();
    renderAllDbMultiDropdowns();

    const gen = meta.generated_at ? fmtLocalIso(meta.generated_at, { withYear: true, withSeconds: true, withTz: true }) : "";
    const rangeStart = meta.report_min_date || meta.min_date;
    const rangeEnd = meta.report_max_date || meta.max_date;
    const sinceInput = el("dbReportedSince");
    if (sinceInput) {
      if (rangeStart) sinceInput.min = rangeStart;
      if (rangeEnd) sinceInput.max = rangeEnd;
    }
    syncReportedSinceUi();
    const rangeTxt = meta.report_min_date
      ? `Reports ${rangeStart} to ${rangeEnd}`
      : `${rangeStart} to ${rangeEnd}`;
    const baseTxt = `Updated ${gen} · ${meta.total_prints.toLocaleString()} prints · ${meta.total_issuers.toLocaleString()} issuers · ${rangeTxt}`;
    if (meta.slice_count > 0 && meta.slice_date) {
      el("freshnessBadge").innerHTML = `<span class="live-slice-tag">LIVE ${escapeHtml(meta.slice_date)} (${meta.slice_count.toLocaleString()} slices)</span>${escapeHtml(baseTxt)}`;
    } else {
      el("freshnessBadge").textContent = baseTxt;
    }
  }

  function computeFilteredData() {
    const f = getFilters();
    updateFilterSettingsIndicator(f);

    const cleanRows = [];
    for (const r of state.rows) {
      if (f.hideBilateral && isBilateralAction(r.source)) continue;
      if (f.hideChumBucket && (isChumBucket(r.source) || isLifecycleUnpriced(r.source))) continue;
      if (r.spread === null || r.spread === undefined || !Number.isFinite(r.spread) || r.spread < 0.5 || r.spread > f.outlierCap) continue;
      if (f.hideAmbiguous && r.source === "ufro_ambiguous") continue;
      if (f.hideCappedUfro && isFlaggedCappedUfro(r.source, r.isCapped)) continue;
      cleanRows.push(r);
    }

    // Determine latest date and 30-day cutoff for smart groupings
    const maxDate =
      (state.raw.dates && state.raw.dates.length
        ? state.raw.dates[state.raw.dates.length - 1]
        : cleanRows.reduce((m, r) => (r.date > m ? r.date : m), "")) || "";
    const cutoff30 = maxDate
      ? new Date(Date.parse(`${maxDate}T00:00:00Z`) - 30 * 86400000).toISOString().slice(0, 10)
      : "";

    // Gather per-issuer statistics across cleaned rows
    const firstDateByIssuer = new Map();
    const prints30dByIssuer = new Map();
    const vol30dByIssuer = new Map();
    const lastTsByIssuer = new Map();
    const lastSpreadByIssuer = new Map();
    const clean5yDateByIssuer = new Map();
    const trustedCountByIssuer = new Map();
    const trustedTenorDateByIssuer = new Map();
    const trusted5yCountByIssuer = new Map();
    const trusted5yDateByIssuer = new Map();

    for (const r of cleanRows) {
      const iss = r.issuer;
      const prevFirst = firstDateByIssuer.get(iss);
      if (!prevFirst || r.date < prevFirst) firstDateByIssuer.set(iss, r.date);

      if (cutoff30 && r.date >= cutoff30) {
        prints30dByIssuer.set(iss, (prints30dByIssuer.get(iss) || 0) + 1);
        if (r.notionalM > 0) vol30dByIssuer.set(iss, (vol30dByIssuer.get(iss) || 0) + r.notionalM);
      }

      if (r.ts >= (lastTsByIssuer.get(iss) ?? -Infinity)) {
        lastTsByIssuer.set(iss, r.ts);
        lastSpreadByIssuer.set(iss, r.spread);
      }

      if (r.tenor === "5Y") {
        let dm = clean5yDateByIssuer.get(iss);
        if (!dm) {
          dm = new Map();
          clean5yDateByIssuer.set(iss, dm);
        }
        if (!dm.has(r.date)) dm.set(r.date, []);
        dm.get(r.date).push(r.spread);
      }

      if (r.source !== "ufro_ambiguous" && !UNVERIFIED_CAPPED_UFRO_SOURCES.has(r.source) && !isBilateralAction(r.source) && !isLifecycleUnpriced(r.source) && !isChumBucket(r.source)) {
        trustedCountByIssuer.set(iss, (trustedCountByIssuer.get(iss) || 0) + 1);
        let tm = trustedTenorDateByIssuer.get(iss);
        if (!tm) {
          tm = new Map();
          trustedTenorDateByIssuer.set(iss, tm);
        }
        let dm = tm.get(r.tenor);
        if (!dm) {
          dm = new Map();
          tm.set(r.tenor, dm);
        }
        if (!dm.has(r.date)) dm.set(r.date, []);
        dm.get(r.date).push(r.spread);

        if (r.tenor === "5Y") {
          trusted5yCountByIssuer.set(iss, (trusted5yCountByIssuer.get(iss) || 0) + 1);
          let dm5 = trusted5yDateByIssuer.get(iss);
          if (!dm5) {
            dm5 = new Map();
            trusted5yDateByIssuer.set(iss, dm5);
          }
          if (!dm5.has(r.date)) dm5.set(r.date, []);
          dm5.get(r.date).push(r.spread);
        }
      }
    }

    // Compute Top 10 Worst on cleaned 5Y daily medians (for badges & Database filter)
    const pool5y = trusted5yDateByIssuer.size ? trusted5yDateByIssuer : trustedTenorDateByIssuer;
    let eligible5y = new Set(
      [...trusted5yCountByIssuer.entries()].filter(([, cnt]) => cnt >= f.minPrintsTop10).map(([iss]) => iss)
    );
    if (!eligible5y.size) {
      eligible5y = new Set(pool5y.keys());
    }
    const latest5yScores = [];
    if (trusted5yDateByIssuer.size) {
      for (const [iss, dm] of trusted5yDateByIssuer.entries()) {
        if (!eligible5y.has(iss)) continue;
        const sortedDates = [...dm.keys()].sort();
        latest5yScores.push({ issuer: iss, spread: median(dm.get(sortedDates[sortedDates.length - 1])) });
      }
    } else {
      for (const [iss, tm] of trustedTenorDateByIssuer.entries()) {
        let best = -Infinity;
        for (const dm of tm.values()) {
          const sortedDates = [...dm.keys()].sort();
          const m = median(dm.get(sortedDates[sortedDates.length - 1]));
          if (m > best) best = m;
        }
        if (Number.isFinite(best)) latest5yScores.push({ issuer: iss, spread: best });
      }
    }
    latest5yScores.sort((a, b) => b.spread - a.spread);
    state.top10Worst = new Set(latest5yScores.slice(0, 10).map((x) => x.issuer));

    const availSet = new Set(cleanRows.map((r) => r.issuer));
    state.cleanRows = cleanRows;
    state.allAvailable = [...availSet].sort((a, b) => a.localeCompare(b));

    // Build all Grouping sets
    const gSets = new Map();

    // 1. Smart: Core AI (purely theme-driven across AI buildout & supply-chain themes)
    const coreAiSet = new Set();
    for (const iss of state.allAvailable) {
      if (isCoreAiIssuer(iss)) {
        coreAiSet.add(iss);
      }
    }
    gSets.set("smart:core_ai", coreAiSet);

    // 2. Smart: Bottom Barrel (worst 25 any tenor)
    let eligibleAll = new Set(
      [...trustedCountByIssuer.entries()].filter(([, cnt]) => cnt >= f.minPrintsTop10).map(([iss]) => iss)
    );
    if (!eligibleAll.size) {
      eligibleAll = new Set(trustedTenorDateByIssuer.keys());
    }
    const worstAnyScores = [];
    for (const [iss, tm] of trustedTenorDateByIssuer.entries()) {
      if (!eligibleAll.has(iss)) continue;
      let maxVal = -Infinity;
      for (const dm of tm.values()) {
        const sortedDates = [...dm.keys()].sort();
        const m = median(dm.get(sortedDates[sortedDates.length - 1]));
        if (!Number.isFinite(m)) continue;
        if (m > maxVal) maxVal = m;
      }
      if (Number.isFinite(maxVal)) worstAnyScores.push({ issuer: iss, spread: maxVal });
    }
    worstAnyScores.sort((a, b) => b.spread - a.spread || a.issuer.localeCompare(b.issuer));
    gSets.set("smart:bottom_barrel", new Set(worstAnyScores.slice(0, 25).map((x) => x.issuer)));

    // 3. Smart: Most Active (top 25 by prints in past 30 days)
    const activeScores = [...prints30dByIssuer.entries()]
      .filter(([, cnt]) => cnt > 0)
      .map(([issuer, cnt]) => ({ issuer, cnt, vol: vol30dByIssuer.get(issuer) || 0 }));
    activeScores.sort((a, b) => b.cnt - a.cnt || b.vol - a.vol || a.issuer.localeCompare(b.issuer));
    gSets.set("smart:most_active", new Set(activeScores.slice(0, 25).map((x) => x.issuer)));

    // 5. Smart: New (30d) (first seen in past 30 days)
    const new30Set = new Set();
    if (cutoff30) {
      for (const iss of state.allAvailable) {
        if ((firstDateByIssuer.get(iss) || "") >= cutoff30) new30Set.add(iss);
      }
    }
    gSets.set("smart:new_30d", new30Set);

    // 6. Quality groupings (matching Database tier classification)
    for (const qDef of QUALITY_GROUPING_DEFS) gSets.set(qDef.key, new Set());
    // 7. Theme groupings (matching Database theme classification)
    for (const tDef of [...THEME_DEFS, THEME_DEFAULT]) gSets.set(`theme:${tDef.key}`, new Set());

    for (const iss of state.allAvailable) {
      let refSpread = lastSpreadByIssuer.get(iss);
      const dm5 = clean5yDateByIssuer.get(iss);
      if (dm5 && dm5.size) {
        const sortedDates = [...dm5.keys()].sort();
        const m5 = median(dm5.get(sortedDates[sortedDates.length - 1]));
        if (Number.isFinite(m5)) refSpread = m5;
      }
      const tierKey = classifyTier(refSpread).tierKey;
      const qSet = gSets.get(`quality:${tierKey}`);
      if (qSet) qSet.add(iss);

      const themeKey = classifyIssuerTheme(iss).themeKey;
      const tSet = gSets.get(`theme:${themeKey}`);
      if (tSet) tSet.add(iss);
    }

    state.groupingSets = gSets;

    // Resolve final watchlist = union(selectedGroupings) + manualAdded - manualRemoved
    const resolved = new Set();
    for (const gk of state.selectedGroupings) {
      const mem = gSets.get(gk);
      if (!mem) continue;
      for (const iss of mem) {
        if (availSet.has(iss)) resolved.add(iss);
      }
    }
    const rawIssuerSet = new Set(state.raw?.issuers || []);
    for (const iss of state.manualAdded) {
      if (availSet.has(iss) || rawIssuerSet.has(iss)) resolved.add(iss);
    }
    for (const iss of state.manualRemoved) {
      resolved.delete(iss);
    }
    state.selectedIssuers = resolved;
    state.wlRowByIssuer = aggregateIssuerRows(cleanRows).rowByIssuer;

    renderWatchlistControls();
    return cleanRows.filter((r) => state.selectedIssuers.has(r.issuer));
  }

  function renderGroupingsDropdown() {
    const summaryEl = el("groupingsSummary");
    const listEl = el("groupingsList");
    if (!summaryEl || !listEl) return;

    const selList = [...state.selectedGroupings];
    if (!selList.length) {
      summaryEl.textContent = "Select groupings…";
    } else if (selList.length <= 2) {
      summaryEl.textContent = `${selList.map(getGroupingLabel).join(", ")} (${state.selectedIssuers.size})`;
    } else {
      summaryEl.textContent = `${selList.length} groupings selected (${state.selectedIssuers.size})`;
    }

    const prevScroll = listEl.scrollTop;
    const renderOption = (key, label, desc) => {
      const count = state.groupingSets.get(key)?.size || 0;
      const checked = state.selectedGroupings.has(key) ? "checked" : "";
      return `<label class="groupings-option" title="${escapeHtml(desc || label)}">
        <span class="groupings-opt-main">
          <input type="checkbox" value="${escapeHtml(key)}" ${checked} />
          <span class="groupings-opt-label">${escapeHtml(label)}</span>
        </span>
        <span class="groupings-opt-count">${count.toLocaleString()}</span>
      </label>`;
    };

    const parts = [
      `<div class="groupings-category">Smart Groupings</div>`,
      ...SMART_GROUPING_DEFS.map((d) => renderOption(d.key, d.label, d.desc)),
      `<div class="groupings-category">Quality</div>`,
      ...QUALITY_GROUPING_DEFS.map((d) => renderOption(d.key, d.label, d.desc)),
      `<div class="groupings-category">Theme</div>`,
      ...[...THEME_DEFS, THEME_DEFAULT].map((d) => {
        const key = `theme:${d.key}`;
        const count = state.groupingSets.get(key)?.size || 0;
        const checked = state.selectedGroupings.has(key) ? "checked" : "";
        return `<label class="groupings-option" title="${escapeHtml(`${d.label} (${Math.round(d.recovery * 100)}% recovery)`)}">
          <span class="groupings-opt-main">
            <input type="checkbox" value="${escapeHtml(key)}" ${checked} />
            <span class="groupings-theme-icon ${d.cls}">${themeIconSvg(d.key)}</span>
            <span class="groupings-opt-label">${escapeHtml(d.label)}</span>
          </span>
          <span class="groupings-opt-count">${count.toLocaleString()}</span>
        </label>`;
      }),
    ];
    listEl.innerHTML = parts.join("");
    listEl.scrollTop = prevScroll;
  }

  function renderWatchlistColsMenu() {
    const listEl = el("wlColsList");
    const btnEl = el("wlColsBtn");
    if (!listEl || !btnEl) return;

    const isDefault =
      state.wlPerfCols.length === WL_DEFAULT_PERF_COLS.length &&
      state.wlPrintCols.length === WL_DEFAULT_PRINT_COLS.length &&
      state.wlCols.size === WL_DEFAULT_COLS.length &&
      WL_DEFAULT_COLS.every((k) => state.wlCols.has(k));
    const totalCount = state.wlCols.size + state.wlPerfCols.length + state.wlPrintCols.length;
    btnEl.textContent = isDefault ? "Columns ▾" : `Columns (${totalCount}) ▾`;

    const prevScroll = listEl.scrollTop;
    const parts = [renderCustomColsSectionHtml(state.wlPerfCols, state.wlPrintCols, "wl")];
    for (const grp of WL_COL_GROUPS) {
      parts.push(`<div class="groupings-category">${escapeHtml(grp.label)}</div>`);
      if (grp.label === "Core Columns") {
        parts.push(`<label class="groupings-option wl-cols-locked" title="Issuer column is always pinned">
          <span class="groupings-opt-main">
            <input type="checkbox" checked disabled />
            <span class="groupings-opt-label">Issuer (pinned)</span>
          </span>
        </label>`);
      }
      for (const c of grp.cols) {
        const checked = state.wlCols.has(c.key) ? "checked" : "";
        parts.push(`<label class="groupings-option">
          <span class="groupings-opt-main">
            <input type="checkbox" value="${escapeHtml(c.key)}" ${checked} />
            <span class="groupings-opt-label">${escapeHtml(c.label)}</span>
          </span>
        </label>`);
      }
    }
    listEl.innerHTML = parts.join("");
    listEl.scrollTop = prevScroll;
  }

  function clampColsMenuToViewport(menuEl, btnEl) {
    if (!menuEl || !btnEl) return;
    menuEl.style.left = "";
    menuEl.style.right = "";
    const btnRect = btnEl.getBoundingClientRect();
    const menuW = Math.min(menuEl.offsetWidth || 286, window.innerWidth - 16);
    if (btnRect.right - menuW < 8) {
      const targetLeft = Math.max(8, Math.min(btnRect.left, window.innerWidth - menuW - 8));
      const offsetLeft = targetLeft - btnRect.left;
      menuEl.style.left = `${Math.round(offsetLeft)}px`;
      menuEl.style.right = "auto";
    } else {
      menuEl.style.left = "auto";
      menuEl.style.right = "0px";
    }
  }

  function setDbSumColsOpen(open) {
    state.dbSumColsOpen = Boolean(open);
    const menuEl = el("dbSumColsMenu");
    const btnEl = el("dbSumColsBtn");
    menuEl?.classList.toggle("hidden", !state.dbSumColsOpen);
    btnEl?.setAttribute("aria-expanded", String(state.dbSumColsOpen));
    if (state.dbSumColsOpen) {
      renderDbSumColsMenu();
      clampColsMenuToViewport(menuEl, btnEl);
    }
  }

  function renderDbSumColsMenu() {
    const listEl = el("dbSumColsList");
    const btnEl = el("dbSumColsBtn");
    if (!btnEl) return;
    const isDefault =
      state.dbPerfCols.length === DB_DEFAULT_PERF_COLS.length &&
      state.dbPrintCols.length === DB_DEFAULT_PRINT_COLS.length &&
      state.dbSumCols.size === DB_SUM_DEFAULT_COLS.length &&
      DB_SUM_DEFAULT_COLS.every((k) => state.dbSumCols.has(k));
    const totalCount = state.dbSumCols.size + state.dbPerfCols.length + state.dbPrintCols.length;
    btnEl.textContent = isDefault ? "Columns ▾" : `Columns (${totalCount}) ▾`;
    if (!listEl) return;

    const prevScroll = listEl.scrollTop;
    const parts = [renderCustomColsSectionHtml(state.dbPerfCols, state.dbPrintCols, "db")];
    for (const grp of DB_SUM_COL_GROUPS) {
      parts.push(`<div class="groupings-category">${escapeHtml(grp.label)}</div>`);
      if (grp.label === "Core Summary") {
        parts.push(`<label class="groupings-option wl-cols-locked" title="Watchlist and Issuer columns are always pinned">
          <span class="groupings-opt-main">
            <input type="checkbox" checked disabled />
            <span class="groupings-opt-label">Watchlist &amp; Issuer (pinned)</span>
          </span>
        </label>`);
      }
      for (const c of grp.cols) {
        const checked = state.dbSumCols.has(c.key) ? "checked" : "";
        parts.push(`<label class="groupings-option">
          <span class="groupings-opt-main">
            <input type="checkbox" value="${escapeHtml(c.key)}" ${checked} />
            <span class="groupings-opt-label">${escapeHtml(c.label)}</span>
          </span>
        </label>`);
      }
    }
    listEl.innerHTML = parts.join("");
    listEl.scrollTop = prevScroll;
  }

  function closePerfEditPopover() {
    state.perfPopover = null;
    el("perfEditPopover")?.classList.add("hidden");
  }

  function openPerfEditPopover(target, id, anchorEl, kind = "perf") {
    const pop = el("perfEditPopover");
    if (!pop) return;
    const isPrints = kind === "prints";
    const item = (isPrints ? getPrintColsForTarget(target) : getPerfColsForTarget(target)).find((x) => x.id === id);
    if (!item) {
      closePerfEditPopover();
      return;
    }
    state.perfPopover = { target, id, kind: isPrints ? "prints" : "perf" };
    pop.setAttribute("aria-label", isPrints ? "Edit Prints Column" : "Edit Performance Column");
    pop.innerHTML = isPrints ? renderPrintColCardHtml(item, target) : renderPerfCardHtml(item, target);
    pop.classList.remove("hidden");
    const rect = anchorEl.getBoundingClientRect();
    const popW = pop.offsetWidth || 256;
    const popH = pop.offsetHeight || 100;
    const left = Math.min(Math.max(8, rect.left - popW / 2 + rect.width / 2), window.innerWidth - popW - 10);
    let top = rect.bottom + 6;
    if (top + popH > window.innerHeight - 10) {
      top = Math.max(8, rect.top - popH - 6);
    }
    pop.style.left = `${left.toFixed(0)}px`;
    pop.style.top = `${top.toFixed(0)}px`;
  }

  function addCustomPerfCol(target) {
    const arr = target === "wl" ? state.wlPerfCols : state.dbPerfCols;
    const existingSig = new Set(arr.map((x) => `${x.tenor}|${x.window}|${x.unit}`));
    const preset =
      PERF_PRESETS.find((pr) => !existingSig.has(`${pr.tenor}|${pr.window}|${pr.unit}`)) ||
      { tenor: "5Y", window: "1M", unit: "%" };
    const newCol = {
      id: `perf_${target}_${Date.now()}_${Math.floor(Math.random() * 1000)}`,
      tenor: preset.tenor,
      window: preset.window,
      unit: preset.unit,
    };
    arr.push(newCol);
    if (target === "wl") {
      savePerfCols(WL_PERF_COLS_KEY, arr);
      renderWatchlistColsMenu();
      renderWatchlistTable();
    } else {
      savePerfCols(DB_PERF_COLS_KEY, arr);
      renderDbSumColsMenu();
      renderDatabaseTable();
    }
  }

  function updateCustomPerfCol(target, id, field, val) {
    const arr = target === "wl" ? state.wlPerfCols : state.dbPerfCols;
    const p = arr.find((x) => x.id === id);
    if (!p) return;
    if (field === "tenor" && TENOR_ORDER.includes(val)) p.tenor = val;
    else if (field === "window" && PERF_WINDOW_MAP.has(val)) p.window = val;
    else if (field === "unit" && (val === "%" || val === "bps")) p.unit = val;
    else return;
    if (target === "wl") {
      savePerfCols(WL_PERF_COLS_KEY, arr);
      renderWatchlistColsMenu();
      renderWatchlistTable();
    } else {
      savePerfCols(DB_PERF_COLS_KEY, arr);
      renderDbSumColsMenu();
      renderDatabaseTable();
    }
    if (
      state.perfPopover &&
      state.perfPopover.kind === "perf" &&
      state.perfPopover.target === target &&
      state.perfPopover.id === id
    ) {
      const pop = el("perfEditPopover");
      if (pop && !pop.classList.contains("hidden")) {
        pop.innerHTML = renderPerfCardHtml(p, target);
      }
    }
  }

  function deleteCustomPerfCol(target, id) {
    if (target === "wl") {
      state.wlPerfCols = state.wlPerfCols.filter((x) => x.id !== id);
      savePerfCols(WL_PERF_COLS_KEY, state.wlPerfCols);
      if (state.wlSort.col === `perf:${id}`) state.wlSort.col = "5Y";
      renderWatchlistColsMenu();
      renderWatchlistTable();
    } else {
      state.dbPerfCols = state.dbPerfCols.filter((x) => x.id !== id);
      savePerfCols(DB_PERF_COLS_KEY, state.dbPerfCols);
      if (state.dbSort.col === `perf:${id}`) state.dbSort.col = "5Y";
      renderDbSumColsMenu();
      renderDatabaseTable();
    }
    if (
      state.perfPopover &&
      state.perfPopover.kind === "perf" &&
      state.perfPopover.target === target &&
      state.perfPopover.id === id
    ) {
      closePerfEditPopover();
    }
  }

  function addCustomPrintCol(target) {
    const arr = target === "wl" ? state.wlPrintCols : state.dbPrintCols;
    const existingSig = new Set(arr.map((x) => `${x.window}|${x.tenor || "ALL"}`));
    const preset =
      PRINT_COL_PRESETS.find((pr) => !existingSig.has(`${pr.window}|${pr.tenor}`)) ||
      { window: "30D", tenor: "ALL" };
    const newCol = {
      id: `prints_${target}_${Date.now()}_${Math.floor(Math.random() * 1000)}`,
      window: preset.window,
      tenor: preset.tenor,
    };
    arr.push(newCol);
    if (target === "wl") {
      savePrintCols(WL_PRINT_COLS_KEY, arr);
      renderWatchlistColsMenu();
      renderWatchlistTable();
    } else {
      savePrintCols(DB_PRINT_COLS_KEY, arr);
      renderDbSumColsMenu();
      renderDatabaseTable();
    }
  }

  function updateCustomPrintCol(target, id, field, val) {
    const arr = target === "wl" ? state.wlPrintCols : state.dbPrintCols;
    const p = arr.find((x) => x.id === id);
    if (!p) return;
    if (field === "window" && PRINT_LOOKBACK_MAP.has(val)) p.window = val;
    else if (field === "tenor" && (val === "ALL" || TENOR_ORDER.includes(val))) p.tenor = val;
    else return;
    if (target === "wl") {
      savePrintCols(WL_PRINT_COLS_KEY, arr);
      renderWatchlistColsMenu();
      renderWatchlistTable();
    } else {
      savePrintCols(DB_PRINT_COLS_KEY, arr);
      renderDbSumColsMenu();
      renderDatabaseTable();
    }
    if (
      state.perfPopover &&
      state.perfPopover.kind === "prints" &&
      state.perfPopover.target === target &&
      state.perfPopover.id === id
    ) {
      const pop = el("perfEditPopover");
      if (pop && !pop.classList.contains("hidden")) {
        pop.innerHTML = renderPrintColCardHtml(p, target);
      }
    }
  }

  function deleteCustomPrintCol(target, id) {
    if (target === "wl") {
      state.wlPrintCols = state.wlPrintCols.filter((x) => x.id !== id);
      savePrintCols(WL_PRINT_COLS_KEY, state.wlPrintCols);
      if (state.wlSort.col === `prints:${id}`) state.wlSort.col = "5Y";
      renderWatchlistColsMenu();
      renderWatchlistTable();
    } else {
      state.dbPrintCols = state.dbPrintCols.filter((x) => x.id !== id);
      savePrintCols(DB_PRINT_COLS_KEY, state.dbPrintCols);
      if (state.dbSort.col === `prints:${id}`) state.dbSort.col = "5Y";
      renderDbSumColsMenu();
      renderDatabaseTable();
    }
    if (
      state.perfPopover &&
      state.perfPopover.kind === "prints" &&
      state.perfPopover.target === target &&
      state.perfPopover.id === id
    ) {
      closePerfEditPopover();
    }
  }

  function syncWatchlistFocusHighlight() {
    const tbody = el("watchlistTableBody");
    if (!tbody) return;
    const focusIss = state.tv.mode === "single" ? state.tv.focusIssuer : "";
    tbody.querySelectorAll("tr[data-wl-row]").forEach((tr) => {
      tr.classList.toggle("is-focused", Boolean(focusIss) && tr.getAttribute("data-wl-row") === focusIss);
    });
  }

  function renderWatchlistTable() {
    const thead = el("watchlistTableHead");
    const tbody = el("watchlistTableBody");
    const emptyEl = el("watchlistEmpty");
    if (!thead || !tbody || !emptyEl) return;

    const wlRows = [];
    for (const iss of state.selectedIssuers) {
      const r = state.wlRowByIssuer.get(iss);
      if (r) {
        wlRows.push(r);
      } else {
        wlRows.push({
          issuer: iss,
          group: badgeText(iss),
          ...classifyIssuerTheme(iss),
          tier: "Filtered",
          tierCls: "tier-na",
          tierRank: 0,
          chg5y: null,
          volumeM: 0,
          hasCapped: false,
          total_prints: 0,
          last_trade: "Filtered by sidebar settings",
        });
      }
    }

    if (!wlRows.length) {
      thead.innerHTML = "";
      tbody.innerHTML = "";
      emptyEl.classList.remove("hidden");
      return;
    }
    emptyEl.classList.add("hidden");

    const activePerfCols = state.wlPerfCols.map((p) => ({
      key: `perf:${p.id}`,
      label: formatPerfLabel(p),
      num: true,
      kind: "perf",
      perf: p,
    }));
    const activePrintCols = state.wlPrintCols.map((p) => ({
      key: `prints:${p.id}`,
      label: formatPrintColLabel(p),
      num: true,
      kind: "prints",
      printCol: p,
    }));
    const wlMetricMode = state.wlMetricMode || "pd";
    const activeWlDefs = WL_COL_DEFS.filter((c) => state.wlCols.has(c.key));
    const wlColsOut = [{ key: "issuer", label: "Issuer", num: false, cls: "wl-issuer-col", kind: "issuer" }];
    const emittedPdTenors = new Set();
    const spreadTenorDefs = activeWlDefs.filter((c) => c.kind === "tenor_spread");
    const extraPdTenors = TENOR_ORDER.filter(
      (t) => state.wlCols.has(`pd_${t}`) && !spreadTenorDefs.some((c) => c.tenor === t)
    );
    const activeTenorKeys = [
      ...spreadTenorDefs.map((c) => c.tenor),
      ...(wlMetricMode !== "spread" ? extraPdTenors : []),
    ];
    let insertedPerf = false;
    let insertedPrints = false;
    let insertedBothPd = false;

    const emitBothPdBlock = () => {
      if (insertedBothPd || wlMetricMode !== "both") return;
      insertedBothPd = true;
      for (const t of activeTenorKeys) {
        emittedPdTenors.add(t);
        wlColsOut.push({
          key: `pd_${t}`,
          label: `${t} Def %`,
          num: true,
          kind: "wl_pd",
          tenor: t,
          title: `${t} Implied Default %`,
        });
      }
    };

    for (const c of activeWlDefs) {
      if (c.kind === "tenor_spread") {
        if (wlMetricMode === "pd") {
          emittedPdTenors.add(c.tenor);
          wlColsOut.push({
            key: `pd_${c.tenor}`,
            label: c.tenor,
            num: true,
            kind: "wl_pd",
            tenor: c.tenor,
            title: `${c.tenor} Implied Default %`,
          });
        } else if (wlMetricMode === "both") {
          wlColsOut.push({
            ...c,
            label: `${c.tenor} bps`,
            title: `${c.tenor} CDS Spread (bps)`,
          });
        } else {
          wlColsOut.push({
            ...c,
            title: `${c.tenor} CDS Spread (bps)`,
          });
        }
        continue;
      }

      if (wlMetricMode === "both" && !insertedBothPd && c.kind !== "theme") {
        emitBothPdBlock();
      }

      if (c.kind === "pd") {
        const spTen = c.key.slice(3);
        if (wlMetricMode === "spread" || emittedPdTenors.has(spTen)) continue;
        emittedPdTenors.add(spTen);
        wlColsOut.push({
          key: c.key,
          label: wlMetricMode === "pd" ? spTen : c.label,
          num: true,
          kind: "wl_pd",
          tenor: spTen,
          title: `${spTen} Implied Default %`,
        });
        continue;
      }

      if (c.kind === "rec" && wlMetricMode === "spread") continue;

      if (!insertedPerf && (c.key === "volumeM" || c.key === "total_prints" || c.key === "tierRank" || c.key === "primary_source" || c.key === "last_trade_ts")) {
        wlColsOut.push(...activePerfCols);
        insertedPerf = true;
      }
      wlColsOut.push(c);
      if (c.key === "total_prints") {
        wlColsOut.push(...activePrintCols);
        insertedPrints = true;
      }
    }
    emitBothPdBlock();
    if (!insertedPerf) wlColsOut.push(...activePerfCols);
    if (!insertedPrints) wlColsOut.push(...activePrintCols);
    const cols = wlColsOut;

    let sortCol = state.wlSort.col;
    if (wlMetricMode === "pd" && TENOR_ORDER.includes(sortCol)) {
      sortCol = `pd_${sortCol}`;
    } else if (wlMetricMode === "spread" && sortCol.startsWith("pd_")) {
      sortCol = sortCol.slice(3);
    }
    const validSortKeys = new Set(cols.map((c) => c.key));
    if (sortCol !== "issuer" && !validSortKeys.has(sortCol)) {
      if (validSortKeys.has("pd_5Y")) sortCol = "pd_5Y";
      else if (validSortKeys.has("5Y")) sortCol = "5Y";
      else sortCol = "issuer";
    }
    state.wlSort.col = sortCol;

    const sorted = [...wlRows].sort((a, b) => {
      const va = sortCol.startsWith("perf:")
        ? getPerfSortVal(a, sortCol, "wl")
        : sortCol.startsWith("prints:")
        ? getPrintSortVal(a, sortCol, "wl")
        : a[sortCol];
      const vb = sortCol.startsWith("perf:")
        ? getPerfSortVal(b, sortCol, "wl")
        : sortCol.startsWith("prints:")
        ? getPrintSortVal(b, sortCol, "wl")
        : b[sortCol];
      const aNull = va === null || va === undefined || (typeof va === "number" && !Number.isFinite(va));
      const bNull = vb === null || vb === undefined || (typeof vb === "number" && !Number.isFinite(vb));
      if (aNull && bNull) return a.issuer.localeCompare(b.issuer);
      if (aNull) return 1;
      if (bNull) return -1;
      if (typeof va === "string" && typeof vb === "string") {
        return state.wlSort.asc ? va.localeCompare(vb) : vb.localeCompare(va);
      }
      if (va === vb) return a.issuer.localeCompare(b.issuer);
      return state.wlSort.asc ? va - vb : vb - va;
    });

    thead.innerHTML = `<tr>${cols
      .map((c) => {
        const arrow = sortCol === c.key ? (state.wlSort.asc ? " ▲" : " ▼") : "";
        const thCls = [c.num ? "num" : "", c.cls || ""].filter(Boolean).join(" ");
        const inner =
          c.kind === "perf"
            ? renderPerfThHtml(c, "wl", arrow)
            : c.kind === "prints"
            ? renderPrintThHtml(c, "wl", arrow)
            : `${escapeHtml(c.label)}${arrow}`;
        return `<th class="${thCls}" data-wlsort="${escapeHtml(c.key)}"${c.title ? ` title="${escapeHtml(c.title)}"` : ""}>${inner}</th>`;
      })
      .join("")}</tr>`;

    const focusIss = state.tv.mode === "single" ? state.tv.focusIssuer : "";
    tbody.innerHTML = sorted
      .map((r) => {
        const cells = cols.map((c) => {
          if (c.kind === "issuer") {
            return `<td class="wl-issuer-col"><div class="wl-issuer-cell">
              <button type="button" class="wl-issuer-btn" data-wl-focus="${escapeHtml(r.issuer)}" title="Open ${escapeHtml(r.issuer)} in chart">${escapeHtml(r.issuer)}</button>
              <button type="button" class="wl-remove-btn" data-remove="${escapeHtml(r.issuer)}" aria-label="Remove ${escapeHtml(r.issuer)}" title="Remove from watchlist">×</button>
            </div></td>`;
          }
          if (c.kind === "theme") {
            return `<td class="wl-theme-col">${themeBadgeHtml(r, { iconOnly: true, issuer: r.issuer })}</td>`;
          }
          if (c.kind === "tier") {
            return `<td><span class="badge ${r.tierCls}">${escapeHtml(r.tier)}</span></td>`;
          }
          if (c.kind === "tenor_spread") {
            const val = r[c.key];
            if (val === null || val === undefined || !Number.isFinite(val)) {
              return `<td class="num">—</td>`;
            }
            const pdVal = r[`pd_${c.key}`];
            const cCls = creditColorClass(val, pdVal);
            const lastTradeTxt = r[`last_trade_${c.key}`] || r.last_trade || "—";
            const tipPlain = `${c.key} CDS: ${fmtNum(val, 1)} bps · Inferred Default Odds: ${fmtPdText(pdVal)} · Last Trade: ${lastTradeTxt} (${r.recoveryPct}% rec)`;
            return `<td class="num"><span class="wl-spread-cell ${cCls}" data-wl-issuer="${escapeHtml(r.issuer)}" data-wl-tenor="${escapeHtml(c.key)}" aria-label="${escapeHtml(tipPlain)}">${escapeHtml(fmtCompactSpread(val))}</span></td>`;
          }
          if (c.kind === "vol") {
            return `<td class="num">${escapeHtml(fmtCompactVol(r.volumeM, r.hasCapped))}</td>`;
          }
          if (c.kind === "int") {
            return `<td class="num">${r[c.key].toLocaleString()}</td>`;
          }
          if (c.kind === "rec") {
            return `<td class="num">${r.recoveryPct}%</td>`;
          }
          if (c.kind === "wl_pd" || c.kind === "pd") {
            const spKey = c.tenor || c.key.slice(3);
            const pdVal = r[c.key];
            if (pdVal === null || pdVal === undefined || !Number.isFinite(pdVal)) {
              return `<td class="num">—</td>`;
            }
            const spVal = r[spKey];
            const cCls = creditColorClass(spVal, pdVal);
            const lastTradeTxt = r[`last_trade_${spKey}`] || r.last_trade || "—";
            const tipPlain = `${spKey} Inferred Default Odds: ${fmtPdText(pdVal)} · CDS: ${fmtNum(spVal, 1)} bps · Last Trade: ${lastTradeTxt} (${r.recoveryPct}% rec)`;
            return `<td class="num"><span class="wl-spread-cell ${cCls}" data-wl-issuer="${escapeHtml(r.issuer)}" data-wl-tenor="${escapeHtml(spKey)}" aria-label="${escapeHtml(tipPlain)}">${escapeHtml(fmtPdText(pdVal))}</span></td>`;
          }
          if (c.kind === "perf") {
            return renderPerfCellHtml(r, c.perf);
          }
          if (c.kind === "prints") {
            return renderPrintCellHtml(r, c.printCol);
          }
          if (c.kind === "date") {
            return `<td>${escapeHtml(r.last_trade)}</td>`;
          }
          return `<td>${escapeHtml(r[c.key] ?? "—")}</td>`;
        });
        const isFocus = Boolean(focusIss) && r.issuer === focusIss;
        return `<tr class="${isFocus ? "is-focused" : ""}" data-wl-row="${escapeHtml(r.issuer)}">${cells.join("")}</tr>`;
      })
      .join("");
  }

  function renderWatchlistControls() {
    renderGroupingsDropdown();
    renderWatchlistColsMenu();
    el("watchlistCountLabel").textContent = `Issuer Watchlist (${state.selectedIssuers.size.toLocaleString()} of ${state.allAvailable.length.toLocaleString()})`;
    renderWatchlistTable();
    const watchedKpi = el("dbKpiWatched");
    if (watchedKpi) watchedKpi.textContent = `${state.selectedIssuers.size.toLocaleString()} selected`;
  }

  function isMobileViewport() {
    return window.matchMedia("(max-width: 640px)").matches;
  }

  function isCompactViewport() {
    return window.matchMedia("(max-width: 960px)").matches;
  }

  function destroyTvCharts() {
    if (tvMainChart) {
      tvMainChart.remove();
      tvMainChart = null;
    }
    if (tvTapeChart) {
      tvTapeChart.remove();
      tvTapeChart = null;
    }
  }

  function tvMetricVal(spreadBps, tenorKey, recovery, solverRecovery = null) {
    if (state.tv.metric === "pd") {
      return computeImpliedDefaultPct(spreadBps, tenorKey, recovery, solverRecovery);
    }
    return Number.isFinite(spreadBps) && spreadBps > 0 ? spreadBps : null;
  }

  function tvFormatVal(v) {
    if (v === null || v === undefined || !Number.isFinite(v)) return "—";
    if (state.tv.metric === "pd") {
      return v > 0 && v < 0.05 ? "<0.1%" : `${fmtNum(v, 1)}%`;
    }
    return `${fmtNum(v, 1)} bps`;
  }

  function tvPriceFormatter(v) {
    if (!Number.isFinite(v)) return "";
    return state.tv.metric === "pd" ? `${v.toFixed(1)}%` : `${v.toFixed(1)} bps`;
  }

  function buildDailyBars(rows, tenorKey, recovery) {
    const byDate = new Map();
    for (const r of rows) {
      const val = tvMetricVal(r.spread, tenorKey, recovery, r.effRec);
      if (val === null || !Number.isFinite(val) || val <= 0) continue;
      if (!byDate.has(r.date)) byDate.set(r.date, []);
      byDate.get(r.date).push({ ts: r.ts, val, notionalM: r.notionalM || 0 });
    }
    const dates = [...byDate.keys()].sort();
    const bars = [];
    for (const d of dates) {
      const list = byDate.get(d);
      list.sort((a, b) => a.ts - b.ts);
      const vals = list.map((x) => x.val);
      const open = vals[0];
      const close = vals[vals.length - 1];
      let high = -Infinity;
      let low = Infinity;
      let volM = 0;
      for (const item of list) {
        if (item.val > high) high = item.val;
        if (item.val < low) low = item.val;
        if (item.notionalM > 0) volM += item.notionalM;
      }
      bars.push({
        time: d,
        open: Number(open.toFixed(2)),
        high: Number(high.toFixed(2)),
        low: Number(low.toFixed(2)),
        close: Number(close.toFixed(2)),
        med: Number(median(vals).toFixed(2)),
        volM: Number(volM.toFixed(2)),
        count: vals.length,
      });
    }
    return bars;
  }

  function computeSmaSeries(bars, period) {
    if (!bars.length) return [];
    const eff = bars.length >= period ? period : Math.max(2, bars.length);
    if (bars.length < 2) return [];
    const out = [];
    let sum = 0;
    for (let i = 0; i < bars.length; i++) {
      sum += bars[i].med;
      if (i >= eff) sum -= bars[i - eff].med;
      if (i >= eff - 1) {
        out.push({ time: bars[i].time, value: Number((sum / eff).toFixed(2)) });
      }
    }
    return out;
  }

  function buildUniqueTimePoints(rows, tenorKey) {
    const sorted = [...rows].sort((a, b) => a.ts - b.ts);
    const points = [];
    const metaByTime = new Map();
    let prev = -Infinity;
    for (const r of sorted) {
      const tInfo = classifyIssuerTheme(r.issuer);
      const v = tvMetricVal(r.spread, tenorKey, tInfo.recovery, r.effRec);
      if (v === null || !Number.isFinite(v) || v <= 0) continue;
      let t = Math.floor(r.ts);
      if (t <= prev) t = prev + 1;
      prev = t;
      points.push({ time: t, value: Number(v.toFixed(2)) });
      metaByTime.set(t, { ...r, plotVal: v, themeInfo: tInfo });
    }
    return { points, metaByTime };
  }

  function createTvChartInstance(container, { isIntraday = false, scaleMode = "normal", showVol = false } = {}) {
    const isDark = state.theme === "dark";
    const bg = isDark ? "#131b26" : "#ffffff";
    const textCol = isDark ? "#94a3b8" : "#475569";
    const gridCol = isDark ? "rgba(38, 50, 68, 0.55)" : "#eef2f7";
    const borderCol = isDark ? "#263244" : "#d7e0ea";
    const crossCol = isDark ? "#475569" : "#94a3b8";

    const modeEnum =
      scaleMode === "log"
        ? LightweightCharts.PriceScaleMode.Logarithmic
        : scaleMode === "pct"
        ? LightweightCharts.PriceScaleMode.Percentage
        : LightweightCharts.PriceScaleMode.Normal;

    return LightweightCharts.createChart(container, {
      autoSize: true,
      layout: {
        background: { type: "solid", color: bg },
        textColor: textCol,
        fontFamily: '"JetBrains Mono", "Inter", ui-monospace, monospace',
        fontSize: isMobileViewport() ? 10 : 11,
      },
      grid: {
        vertLines: { color: gridCol },
        horzLines: { color: gridCol },
      },
      crosshair: {
        mode: LightweightCharts.CrosshairMode.Normal,
        vertLine: { color: crossCol, labelBackgroundColor: "#2563eb" },
        horzLine: { color: crossCol, labelBackgroundColor: "#2563eb" },
      },
      rightPriceScale: {
        mode: modeEnum,
        borderColor: borderCol,
        scaleMargins: { top: 0.14, bottom: showVol ? 0.25 : 0.08 },
      },
      timeScale: {
        borderColor: borderCol,
        timeVisible: isIntraday,
        secondsVisible: false,
        rightOffset: 4,
        ...(isIntraday
          ? {
              tickMarkFormatter: (time, tickMarkType) => {
                if (typeof time !== "number") return fmtBusinessDate(time);
                const d = new Date(time * 1000);
                if (tickMarkType === 0) return String(d.getFullYear());
                if (tickMarkType === 1) return MONTH_NAMES[d.getMonth()];
                if (tickMarkType === 2) return `${MONTH_NAMES[d.getMonth()]} ${d.getDate()}`;
                return fmtLocalClock(d, tickMarkType === 4);
              },
            }
          : {}),
      },
      localization: {
        priceFormatter: tvPriceFormatter,
        timeFormatter: (time) => {
          if (typeof time === "number") {
            return fmtLocalDateTime(time, { withYear: false });
          }
          return fmtBusinessDate(time);
        },
      },
      handleScroll: {
        mouseWheel: true,
        pressedMouseMove: true,
        horzTouchDrag: true,
        vertTouchDrag: false,
      },
      handleScale: {
        axisPressedMouseMove: true,
        mouseWheel: true,
        pinch: true,
      },
    });
  }

  function hexToRgba(hex, alpha) {
    const h = String(hex || "").replace("#", "");
    if (h.length !== 6) return `rgba(59, 130, 246, ${alpha})`;
    const r = parseInt(h.slice(0, 2), 16);
    const g = parseInt(h.slice(2, 4), 16);
    const b = parseInt(h.slice(4, 6), 16);
    return `rgba(${r}, ${g}, ${b}, ${alpha})`;
  }

  function getActiveSingleTenors() {
    const list = TENOR_ORDER.filter((t) => state.tv.tenors.has(t));
    if (!list.length) {
      const fallback = TENOR_ORDER.includes(state.tv.tenor) ? state.tv.tenor : "5Y";
      state.tv.tenors.add(fallback);
      return [fallback];
    }
    return list;
  }

  function getMarketEndDate() {
    const now = new Date();
    const dow = now.getDay();
    if (dow === 0) now.setDate(now.getDate() - 2);
    else if (dow === 6) now.setDate(now.getDate() - 1);
    const todayWeekday = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
    const dsMax = state.raw?.meta?.max_date || "";
    return dsMax > todayWeekday ? dsMax : todayWeekday;
  }

  function buildTradingCalendar(startIso, endIso, extraDates = []) {
    if (!startIso) return [];
    const finalEnd = endIso && endIso >= startIso ? endIso : startIso;
    const extraSet = new Set(extraDates);
    const out = [];
    const d = new Date(`${startIso}T00:00:00Z`);
    const endMs = Date.parse(`${finalEnd}T00:00:00Z`);
    while (d.getTime() <= endMs) {
      const iso = d.toISOString().slice(0, 10);
      const dow = d.getUTCDay();
      if ((dow >= 1 && dow <= 5) || extraSet.has(iso)) {
        out.push(iso);
      }
      d.setUTCDate(d.getUTCDate() + 1);
    }
    return out;
  }

  function applyTvDateRange(chart, allDates) {
    if (!chart) return;
    if (!allDates || allDates.length <= 1 || state.tv.range === "ALL") {
      chart.timeScale().fitContent();
      return;
    }
    const days = TV_RANGE_DAYS[state.tv.range] || 0;
    if (!days) {
      chart.timeScale().fitContent();
      return;
    }
    const maxDate = allDates[allDates.length - 1];
    const maxMs = Date.parse(`${maxDate}T00:00:00Z`);
    const cutoffIso = new Date(maxMs - days * 86400000).toISOString().slice(0, 10);
    let startIdx = allDates.findIndex((d) => d >= cutoffIso);
    if (startIdx <= 0) {
      chart.timeScale().fitContent();
      return;
    }
    if (startIdx >= allDates.length - 1) startIdx = Math.max(0, allDates.length - 2);
    chart.timeScale().setVisibleLogicalRange({
      from: startIdx - 0.5,
      to: allDates.length - 1 + 1.5,
    });
  }

  function filterRowsByTvRange(rows) {
    if (!rows || !rows.length || state.tv.range === "ALL") return rows || [];
    let latestRowDate = "";
    for (const r of rows) {
      if (r.date > latestRowDate) latestRowDate = r.date;
    }
    if (!latestRowDate) return rows;
    if (state.tv.range === "1D") {
      return rows.filter((r) => r.date === latestRowDate);
    }
    const days = TV_RANGE_DAYS[state.tv.range] || 0;
    if (!days) return rows;
    const anchorDate = getMarketEndDate() || latestRowDate;
    const cutoffIso = new Date(Date.parse(`${anchorDate}T00:00:00Z`) - days * 86400000).toISOString().slice(0, 10);
    return rows.filter((r) => r.date >= cutoffIso);
  }

  function syncTvToolbarUI(availTenorSet = null) {
    const tv = state.tv;
    const isSingle = tv.mode === "single";
    const activeTenors = getActiveSingleTenors();
    const isMultiTenor = isSingle && activeTenors.length > 1;
    const isIntraday1D = tv.range === "1D";
    const hideOhlcStyles = isMultiTenor || isIntraday1D;
    const activeScale = isSingle ? tv.singleScale : tv.compareScale;

    document.querySelectorAll("#tvModeGroup .tv-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tvMode === tv.mode);
    });
    el("tvSymbolWrap").classList.toggle("hidden", !isSingle);
    el("tvStyleGroup").classList.toggle("hidden", !isSingle);
    el("tvToggleMa5").classList.toggle("hidden", !isSingle || hideOhlcStyles);
    el("tvToggleMa20").classList.toggle("hidden", !isSingle || hideOhlcStyles);

    const tenorGroup = el("tvTenorGroup");
    if (tenorGroup) tenorGroup.classList.toggle("is-single", isSingle);

    document.querySelectorAll("#tvTenorGroup .tv-btn[data-tv-tenor]").forEach((b) => {
      const t = b.dataset.tvTenor;
      if (isSingle) {
        b.classList.toggle("active", tv.tenors.has(t));
        b.classList.toggle("tv-tenor-empty", Boolean(availTenorSet && !availTenorSet.has(t)));
      } else {
        b.classList.toggle("active", t === tv.tenor);
        b.classList.remove("tv-tenor-empty");
      }
    });

    const allBtn = el("tvTenorAllBtn");
    if (allBtn) {
      allBtn.classList.toggle("hidden", !isSingle);
      const targetList = availTenorSet && availTenorSet.size ? [...availTenorSet] : TENOR_ORDER;
      const allSelected = targetList.length > 0 && targetList.every((t) => tv.tenors.has(t));
      allBtn.classList.toggle("active", isSingle && allSelected);
    }

    const effectiveStyle =
      hideOhlcStyles && (tv.style === "candles" || tv.style === "bars") ? "line" : tv.style;
    document.querySelectorAll("#tvStyleGroup .tv-btn").forEach((b) => {
      const s = b.dataset.tvStyle;
      const hidden = hideOhlcStyles && (s === "candles" || s === "bars");
      b.classList.toggle("hidden", hidden);
      b.classList.toggle("active", s === effectiveStyle);
    });

    document.querySelectorAll("#tvMetricGroup .tv-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tvMetric === tv.metric);
    });
    document.querySelectorAll("#tvScaleGroup .tv-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tvScale === activeScale);
    });
    el("tvToggleMa5").classList.toggle("active", tv.ma5);
    el("tvToggleMa20").classList.toggle("active", tv.ma20);
    el("tvToggleVol").classList.toggle("active", tv.showVol);

    document.querySelectorAll("#tvRangeGroup .tv-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tvRange === tv.range);
    });
  }

  function populateTvIssuerSelect(cleanRows) {
    const sel = el("tvIssuerSelect");
    if (!sel) return;
    const activeTenors = state.tv.mode === "single" ? getActiveSingleTenors() : [state.tv.tenor];
    const activeSet = new Set(activeTenors);
    const singleLbl = activeTenors.length === 1 ? activeTenors[0] : "prints";
    const counts = new Map();
    for (const r of cleanRows) {
      if (activeSet.has(r.tenor)) counts.set(r.issuer, (counts.get(r.issuer) || 0) + 1);
      else if (!counts.has(r.issuer)) counts.set(r.issuer, 0);
    }
    const watched = [...state.selectedIssuers].filter((i) => state.allAvailable.includes(i)).sort((a, b) => a.localeCompare(b));
    const watchedSet = new Set(watched);
    const others = state.allAvailable
      .filter((i) => !watchedSet.has(i))
      .sort((a, b) => (counts.get(b) || 0) - (counts.get(a) || 0) || a.localeCompare(b))
      .slice(0, 120);
    if (state.tv.focusIssuer && !watchedSet.has(state.tv.focusIssuer) && !others.includes(state.tv.focusIssuer) && state.allAvailable.includes(state.tv.focusIssuer)) {
      others.unshift(state.tv.focusIssuer);
    }

    const optHtml = (iss) => {
      const cnt = counts.get(iss) || 0;
      const lbl = cnt > 0 ? `${iss} (${cnt} ${singleLbl})` : iss;
      return `<option value="${escapeHtml(iss)}"${iss === state.tv.focusIssuer ? " selected" : ""}>${escapeHtml(lbl)}</option>`;
    };

    const parts = [];
    if (watched.length) parts.push(`<optgroup label="Active Watchlist">${watched.map(optHtml).join("")}</optgroup>`);
    if (others.length) parts.push(`<optgroup label="Top Active Database Issuers">${others.map(optHtml).join("")}</optgroup>`);
    sel.innerHTML = parts.join("");
    sel.value = state.tv.focusIssuer;

    const watchBtn = el("tvWatchToggleBtn");
    if (watchBtn) {
      const isW = state.selectedIssuers.has(state.tv.focusIssuer);
      watchBtn.textContent = isW ? "★ Watched" : "☆ Watch";
      watchBtn.classList.toggle("active", isW);
    }
  }

  function renderTvTape(tapeRows, { multiTenor = false, activeTenors = [] } = {}) {
    const canvas = el("tvTapeCanvas");
    const emptyEl = el("tvTapeEmpty");
    const legendEl = el("tvTapeLegend");
    const srcWrap = el("tvTapeSources");
    const titleEl = el("tvTapeTitle");

    const tenorLbl = activeTenors.length ? activeTenors.join(", ") : state.tv.tenor;
    const modeLbl = state.tv.mode === "single" ? `${state.tv.focusIssuer} (${tenorLbl})` : `Watchlist (${state.tv.tenor})`;
    const rangeLbl = state.tv.range !== "ALL" ? ` · ${state.tv.range}` : "";
    titleEl.textContent = `Execution Print Tape — ${modeLbl}${rangeLbl} Timestamped DTCC Trades & Notional ($M)`;

    const presentSources = [...new Set(tapeRows.map((r) => r.source))].sort();
    srcWrap.innerHTML = presentSources
      .map((s) => {
        const muted = state.tv.hiddenSources.has(s);
        const col = SOURCE_COLORS[s] || "#94a3b8";
        return `<button type="button" class="tv-source-pill ${muted ? "muted" : ""}" data-tape-src="${escapeHtml(s)}" title="Toggle ${escapeHtml(sourceLabel(s))}"><span class="tv-dot" style="background:${col}"></span>${escapeHtml(sourceLabel(s))}</button>`;
      })
      .join("");

    const activeRows = tapeRows.filter((r) => !state.tv.hiddenSources.has(r.source));
    if (!activeRows.length) {
      canvas.classList.add("hidden");
      legendEl.innerHTML = "";
      emptyEl.textContent = tapeRows.length
        ? "All pricing sources are muted. Click a source pill above to show trades."
        : state.tv.range !== "ALL"
        ? `No ${tenorLbl} execution prints in the selected timeframe (${state.tv.range}).`
        : `No ${tenorLbl} execution prints match the current filters and timeframe.`;
      emptyEl.classList.remove("hidden");
      return;
    }

    canvas.classList.remove("hidden");
    emptyEl.classList.add("hidden");

    const activeScale = state.tv.mode === "single" ? state.tv.singleScale : state.tv.compareScale;
    tvTapeChart = createTvChartInstance(canvas, {
      isIntraday: true,
      scaleMode: activeScale === "pct" ? "normal" : activeScale,
      showVol: true,
    });

    const seriesMetaList = [];
    if (multiTenor) {
      const byTenor = new Map();
      for (const r of activeRows) {
        if (!byTenor.has(r.tenor)) byTenor.set(r.tenor, []);
        byTenor.get(r.tenor).push(r);
      }
      for (const t of TENOR_ORDER) {
        const list = byTenor.get(t);
        if (!list || !list.length) continue;
        const { points, metaByTime } = buildUniqueTimePoints(list, t);
        if (!points.length) continue;
        const s = tvTapeChart.addLineSeries({
          color: TV_TENOR_COLORS[t] || "#94a3b8",
          lineVisible: false,
          pointMarkersVisible: true,
          pointMarkersRadius: isMobileViewport() ? 3.5 : 4.2,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: true,
        });
        s.setData(points);
        seriesMetaList.push({ series: s, metaByTime, lastPoint: points[points.length - 1] });
      }
    } else {
      const bySource = new Map();
      for (const r of activeRows) {
        if (!bySource.has(r.source)) bySource.set(r.source, []);
        bySource.get(r.source).push(r);
      }
      for (const [srcName, list] of bySource.entries()) {
        const { points, metaByTime } = buildUniqueTimePoints(list, state.tv.tenor);
        if (!points.length) continue;
        const s = tvTapeChart.addLineSeries({
          color: SOURCE_COLORS[srcName] || "#94a3b8",
          lineVisible: false,
          pointMarkersVisible: true,
          pointMarkersRadius: isMobileViewport() ? 3.5 : 4.2,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: true,
        });
        s.setData(points);
        seriesMetaList.push({ series: s, metaByTime, lastPoint: points[points.length - 1] });
      }
    }

    // Bottom notional histogram across active tape prints
    const sortedAll = [...activeRows].sort((a, b) => a.ts - b.ts);
    const volPts = [];
    let prevVolT = -Infinity;
    for (const r of sortedAll) {
      if (!r.notionalM || r.notionalM <= 0) continue;
      let t = Math.floor(r.ts);
      if (t <= prevVolT) t = prevVolT + 1;
      prevVolT = t;
      const col = multiTenor
        ? TV_TENOR_COLORS[r.tenor] || "#94a3b8"
        : SOURCE_COLORS[r.source] || "#94a3b8";
      volPts.push({ time: t, value: Number(r.notionalM.toFixed(3)), color: `${col}80` });
    }
    if (volPts.length) {
      const vSer = tvTapeChart.addHistogramSeries({
        priceFormat: { type: "custom", formatter: (v) => `$${v.toFixed(1)}M` },
        priceScaleId: "vol",
        lastValueVisible: false,
        priceLineVisible: false,
      });
      tvTapeChart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.80, bottom: 0 } });
      vSer.setData(volPts);
    }

    tvTapeChart.timeScale().fitContent();

    const defaultRow = sortedAll[sortedAll.length - 1];
    const defaultTenor = defaultRow.tenor || state.tv.tenor;
    const defaultTheme = classifyIssuerTheme(defaultRow.issuer);
    const defaultMeta = {
      ...defaultRow,
      themeInfo: defaultTheme,
      plotVal: tvMetricVal(defaultRow.spread, defaultTenor, defaultTheme.recovery, defaultRow.effRec),
    };

    const renderTapeLegend = (meta) => {
      if (!meta) return;
      const metaTenor = meta.tenor || state.tv.tenor;
      const col = multiTenor
        ? TV_TENOR_COLORS[metaTenor] || "#94a3b8"
        : SOURCE_COLORS[meta.source] || "#94a3b8";
      const pdVal = computeImpliedDefaultPct(meta.spread, metaTenor, meta.themeInfo.recovery, meta.effRec);
      const pdTxt = pdVal !== null ? (pdVal > 0 && pdVal < 0.05 ? "<0.1%" : `${fmtNum(pdVal, 1)}%`) : "—";
      const notTxt = meta.notionalM > 0 ? `$${meta.notionalM.toFixed(2)}M${meta.isCapped ? "+" : ""}` : "n/a";
      const cpnTxt = meta.coupon !== null ? `${meta.coupon.toFixed(0)}bp cpn` : meta.effCoupon !== null && meta.effCoupon !== undefined ? `${meta.effCoupon.toFixed(0)}bp cpn*` : "n/a cpn";
      const pufNote = fmtDistressedPufNote(meta.puf, meta.effRec);
      const tenorBadge = multiTenor
        ? `<span class="tv-tape-tenor" style="background:${col}">${escapeHtml(metaTenor)}</span>`
        : "";
      legendEl.innerHTML = `<div class="tv-ohlc-row">
        <span class="tv-dot" style="background:${col}"></span>
        ${tenorBadge}
        <strong>${escapeHtml(meta.issuer)}</strong>
        <span>${fmtLocalDateTime(meta.ts)}</span>
        <span class="tv-val-hi">${fmtNum(meta.spread, 1)} bps</span>
        <span>Def: ${pdTxt}</span>
        <span>Vol: ${escapeHtml(notTxt)}</span>
        <span>${escapeHtml(cpnTxt)}</span>
        ${pufNote ? `<span class="tv-metric-note">${escapeHtml(pufNote)}</span>` : ""}
        <span>${escapeHtml(sourceLabel(meta.source))}</span>
      </div>`;
    };

    renderTapeLegend(defaultMeta);

    tvTapeChart.subscribeCrosshairMove((param) => {
      if (!param || param.time === undefined || !param.seriesData) {
        renderTapeLegend(defaultMeta);
        return;
      }
      for (const item of seriesMetaList) {
        if (param.seriesData.has(item.series)) {
          const hit = item.metaByTime.get(param.time);
          if (hit) {
            renderTapeLegend(hit);
            return;
          }
        }
      }
      renderTapeLegend(defaultMeta);
    });
  }

  function renderTvSingle(cleanRows) {
    const canvas = el("tvMainCanvas");
    const emptyEl = el("tvMainEmpty");
    const legendEl = el("tvMainLegend");
    const tv = state.tv;

    if (!tv.focusIssuer || !state.allAvailable.includes(tv.focusIssuer)) {
      if (state.allAvailable.includes("CoreWeave")) tv.focusIssuer = "CoreWeave";
      else if (state.allAvailable.includes("Oracle")) tv.focusIssuer = "Oracle";
      else {
        const firstW = [...state.selectedIssuers].find((i) => state.allAvailable.includes(i));
        tv.focusIssuer = firstW || state.allAvailable[0] || "";
      }
    }

    const issuer = tv.focusIssuer;
    const allIssuerRows = issuer ? cleanRows.filter((r) => r.issuer === issuer) : [];
    const availTenorSet = new Set(allIssuerRows.map((r) => r.tenor).filter((t) => TENOR_ORDER.includes(t)));
    syncTvToolbarUI(availTenorSet);
    populateTvIssuerSelect(cleanRows);
    syncWatchlistFocusHighlight();

    if (!issuer) {
      canvas.classList.add("hidden");
      legendEl.innerHTML = "";
      emptyEl.textContent = "No issuers match the current filters.";
      emptyEl.classList.remove("hidden");
      renderTvTape([], { multiTenor: false, activeTenors: getActiveSingleTenors() });
      return;
    }

    const themeInfo = classifyIssuerTheme(issuer);
    const activeTenors = getActiveSingleTenors();
    const isMultiTenor = activeTenors.length > 1;
    const selectedRows = allIssuerRows.filter((r) => activeTenors.includes(r.tenor));

    if (!selectedRows.length) {
      const altTenors = TENOR_ORDER.filter((t) => availTenorSet.has(t));
      canvas.classList.add("hidden");
      legendEl.innerHTML = "";
      emptyEl.textContent = altTenors.length
        ? `No ${activeTenors.join(", ")} prints for ${issuer} in this dataset. Available tenors: ${altTenors.join(", ")}.`
        : `No prints for ${issuer} match the current filters.`;
      emptyEl.classList.remove("hidden");
      renderTvTape([], { multiTenor: isMultiTenor, activeTenors });
      return;
    }

    canvas.classList.remove("hidden");
    emptyEl.classList.add("hidden");

    const metricTag = tv.metric === "pd" ? `Def % (${themeInfo.recoveryPct}% rec)` : "bps";
    const sortedSelected = [...selectedRows].sort((a, b) => a.ts - b.ts);
    const latestQuality = classifyTier(sortedSelected[sortedSelected.length - 1]?.spread ?? NaN);

    // Branch 1: 1D Intraday latest trading day
    if (tv.range === "1D") {
      const dayRows = filterRowsByTvRange(selectedRows);
      const daySorted = [...dayRows].sort((a, b) => a.ts - b.ts);
      const latestDate = daySorted[0]?.date || "";

      tvMainChart = createTvChartInstance(canvas, {
        isIntraday: true,
        scaleMode: tv.singleScale,
        showVol: tv.showVol,
      });

      const tenorEntries = [];
      const seriesMetaList = [];
      for (const t of activeTenors) {
        const tRows = dayRows.filter((r) => r.tenor === t);
        if (!tRows.length) continue;
        const { points, metaByTime } = buildUniqueTimePoints(tRows, t);
        if (!points.length) continue;
        const col = TV_TENOR_COLORS[t] || "#3b82f6";
        let ser;
        if (tv.style === "area") {
          ser = tvMainChart.addAreaSeries({
            lineColor: col,
            topColor: hexToRgba(col, isMultiTenor ? 0.16 : 0.28),
            bottomColor: hexToRgba(col, 0),
            lineWidth: 2,
            pointMarkersVisible: true,
            pointMarkersRadius: isMobileViewport() ? 3.5 : 4.2,
            title: t,
            lastValueVisible: true,
            priceLineVisible: !isMultiTenor,
          });
        } else {
          ser = tvMainChart.addLineSeries({
            color: col,
            lineWidth: 2,
            pointMarkersVisible: true,
            pointMarkersRadius: isMobileViewport() ? 3.5 : 4.2,
            title: t,
            lastValueVisible: true,
            priceLineVisible: !isMultiTenor,
          });
        }
        ser.setData(points);
        const lastMeta = metaByTime.get(points[points.length - 1].time);
        tenorEntries.push({ tenor: t, color: col, series: ser, metaByTime, lastMeta, count: points.length });
        seriesMetaList.push({ series: ser, metaByTime, tenor: t, color: col });
      }

      if (tv.showVol && daySorted.length) {
        const volPts = [];
        let prevVolT = -Infinity;
        for (const r of daySorted) {
          if (!r.notionalM || r.notionalM <= 0) continue;
          let t = Math.floor(r.ts);
          if (t <= prevVolT) t = prevVolT + 1;
          prevVolT = t;
          const col = isMultiTenor
            ? TV_TENOR_COLORS[r.tenor] || "#94a3b8"
            : SOURCE_COLORS[r.source] || "#3b82f6";
          volPts.push({ time: t, value: Number(r.notionalM.toFixed(3)), color: `${col}80` });
        }
        if (volPts.length) {
          const vSer = tvMainChart.addHistogramSeries({
            priceFormat: { type: "custom", formatter: (v) => `$${v.toFixed(1)}M` },
            priceScaleId: "vol",
            lastValueVisible: false,
            priceLineVisible: false,
          });
          tvMainChart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.80, bottom: 0 } });
          vSer.setData(volPts);
        }
      }

      tvMainChart.timeScale().fitContent();
      const plottedLbl = tenorEntries.map((e) => e.tenor).join(" / ");

      const marketEnd = getMarketEndDate();
      const staleNote = latestDate && marketEnd && latestDate < marketEnd
        ? `Last active day: ${latestDate}`
        : latestDate;

      const renderIntradayLegend = (hoverMeta = null) => {
        const titleRow = `<div class="tv-ohlc-row tv-ohlc-title">
          <strong>${escapeHtml(issuer)} · ${escapeHtml(plottedLbl)} (1D Intraday)</strong>
          ${themeBadgeHtml(themeInfo)}
          <span class="badge ${latestQuality.tierCls}">${escapeHtml(latestQuality.tier)}</span>
          <span class="tv-metric-note">${escapeHtml(metricTag)} · ${escapeHtml(staleNote)}</span>
        </div>`;

        if (isMultiTenor) {
          const items = tenorEntries
            .map((e) => {
              const m = hoverMeta && hoverMeta.tenor === e.tenor ? hoverMeta : e.lastMeta;
              const vTxt = m ? tvFormatVal(m.plotVal) : "—";
              return `<span class="tv-multi-item"><span class="tv-dot" style="background:${e.color}"></span><b>${escapeHtml(e.tenor)}</b> ${escapeHtml(vTxt)} <span class="tv-metric-note">(${e.count}p)</span></span>`;
            })
            .join("");
          const hoverTxt = hoverMeta
            ? `<span>· ${escapeHtml(fmtLocalDateTime(hoverMeta.ts))} · Vol: ${hoverMeta.notionalM > 0 ? `$${hoverMeta.notionalM.toFixed(2)}M` : "n/a"} · ${escapeHtml(sourceLabel(hoverMeta.source))}</span>`
            : "";
          legendEl.innerHTML = `${titleRow}<div class="tv-ohlc-row">${items}${hoverTxt}</div>`;
        } else {
          const m = hoverMeta || tenorEntries[0]?.lastMeta;
          if (!m) {
            legendEl.innerHTML = titleRow;
            return;
          }
          const notTxt = m.notionalM > 0 ? `$${m.notionalM.toFixed(2)}M${m.isCapped ? "+" : ""}` : "n/a";
          legendEl.innerHTML = `${titleRow}<div class="tv-ohlc-row">
            <span>${fmtLocalDateTime(m.ts)}</span>
            <span class="tv-val-hi">${tvFormatVal(m.plotVal)}</span>
            <span>Vol: ${escapeHtml(notTxt)}</span>
            <span>${escapeHtml(sourceLabel(m.source))}</span>
          </div>`;
        }
      };

      renderIntradayLegend(null);
      tvMainChart.subscribeCrosshairMove((param) => {
        if (!param || param.time === undefined || !param.seriesData) {
          renderIntradayLegend(null);
          return;
        }
        for (const item of seriesMetaList) {
          if (param.seriesData.has(item.series)) {
            const hit = item.metaByTime.get(param.time);
            if (hit) {
              renderIntradayLegend(hit);
              return;
            }
          }
        }
        renderIntradayLegend(null);
      });

      renderTvTape(dayRows, { multiTenor: isMultiTenor, activeTenors });
      return;
    }

    // Branch 2: Multi-tenor daily comparison for a single issuer
    if (isMultiTenor) {
      tvMainChart = createTvChartInstance(canvas, {
        isIntraday: false,
        scaleMode: tv.singleScale,
        showVol: tv.showVol,
      });

      const tenorBarsList = [];
      const volAgg = new Map();
      const countAgg = new Map();
      const dateSet = new Set();
      let earliestDate = "";
      let latestTradeDate = "";

      for (const t of activeTenors) {
        const tRows = allIssuerRows.filter((r) => r.tenor === t);
        const tBars = buildDailyBars(tRows, t, themeInfo.recovery);
        if (!tBars.length) continue;
        if (!earliestDate || tBars[0].time < earliestDate) earliestDate = tBars[0].time;
        const tLast = tBars[tBars.length - 1].time;
        if (tLast > latestTradeDate) latestTradeDate = tLast;
        const barByTime = new Map();
        for (const b of tBars) {
          barByTime.set(b.time, b);
          dateSet.add(b.time);
          volAgg.set(b.time, (volAgg.get(b.time) || 0) + b.volM);
          countAgg.set(b.time, (countAgg.get(b.time) || 0) + b.count);
        }
        tenorBarsList.push({
          tenor: t,
          color: TV_TENOR_COLORS[t] || "#3b82f6",
          tBars,
          barByTime,
          latestBar: tBars[tBars.length - 1],
        });
      }

      const calendarDates = buildTradingCalendar(earliestDate, getMarketEndDate(), [...dateSet]);
      const tenorEntries = [];

      for (const item of tenorBarsList) {
        const { tenor: t, color: col, tBars, barByTime } = item;
        const hasGaps = tBars.length < calendarDates.length;
        let ser;
        if (tv.style === "area") {
          ser = tvMainChart.addAreaSeries({
            lineColor: col,
            topColor: hexToRgba(col, 0.16),
            bottomColor: hexToRgba(col, 0),
            lineWidth: 2,
            pointMarkersVisible: hasGaps,
            pointMarkersRadius: isMobileViewport() ? 2.5 : 3,
            title: t,
            priceLineVisible: false,
            lastValueVisible: true,
          });
        } else {
          ser = tvMainChart.addLineSeries({
            color: col,
            lineWidth: 2,
            pointMarkersVisible: hasGaps,
            pointMarkersRadius: isMobileViewport() ? 2.5 : 3,
            title: t,
            priceLineVisible: false,
            lastValueVisible: true,
          });
        }
        ser.setData(
          calendarDates.map((d) =>
            barByTime.has(d) ? { time: d, value: barByTime.get(d).med } : { time: d }
          )
        );
        tenorEntries.push({ tenor: t, color: col, barByTime, latestBar: item.latestBar });
      }

      if (tv.showVol && volAgg.size) {
        const vSer = tvMainChart.addHistogramSeries({
          priceFormat: { type: "custom", formatter: (v) => `$${v.toFixed(1)}M` },
          priceScaleId: "vol",
          lastValueVisible: false,
          priceLineVisible: false,
        });
        tvMainChart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.80, bottom: 0 } });
        vSer.setData(
          calendarDates.map((d) => {
            const v = volAgg.get(d) || 0;
            return v > 0
              ? { time: d, value: Number(v.toFixed(2)), color: "rgba(59, 130, 246, 0.28)" }
              : { time: d };
          })
        );
      }

      applyTvDateRange(tvMainChart, calendarDates);

      const plottedLbl = tenorEntries.map((e) => e.tenor).join(" / ");

      const renderMultiLegend = (timeKey = null) => {
        const displayDate = timeKey || latestTradeDate;
        const cSum = countAgg.get(displayDate) || 0;
        const vSum = volAgg.get(displayDate) || 0;
        const items = tenorEntries
          .map((e) => {
            const bar = timeKey ? e.barByTime.get(timeKey) : e.latestBar;
            const vTxt = bar ? tvFormatVal(bar.med) : "—";
            return `<span class="tv-multi-item"><span class="tv-dot" style="background:${e.color}"></span><b>${escapeHtml(e.tenor)}</b> ${escapeHtml(vTxt)}</span>`;
          })
          .join("");
        const tailHtml =
          timeKey && cSum === 0
            ? `<span class="tv-no-trades">No trades (0 contracts)</span>`
            : `<span>Vol: $${fmtNum(vSum, 1)}M (${cSum}p)</span>`;
        legendEl.innerHTML = `<div class="tv-ohlc-row tv-ohlc-title">
          <strong>${escapeHtml(issuer)} · ${escapeHtml(plottedLbl)}</strong>
          ${themeBadgeHtml(themeInfo)}
          <span class="badge ${latestQuality.tierCls}">${escapeHtml(latestQuality.tier)}</span>
          <span class="tv-metric-note">${escapeHtml(metricTag)}</span>
        </div>
        <div class="tv-ohlc-row">
          <span>${escapeHtml(displayDate)}</span>
          ${items}
          ${tailHtml}
        </div>`;
      };

      renderMultiLegend(null);
      tvMainChart.subscribeCrosshairMove((param) => {
        if (!param || !param.time) {
          renderMultiLegend(null);
          return;
        }
        renderMultiLegend(String(param.time));
      });

      renderTvTape(filterRowsByTvRange(selectedRows), { multiTenor: true, activeTenors });
      return;
    }

    // Branch 3: Single-tenor daily OHLC/Area/Line/Bars
    const primaryTenor = activeTenors[0];
    const issuerTenorRows = allIssuerRows.filter((r) => r.tenor === primaryTenor);
    const bars = buildDailyBars(issuerTenorRows, primaryTenor, themeInfo.recovery);

    if (!bars.length) {
      canvas.classList.add("hidden");
      legendEl.innerHTML = "";
      emptyEl.textContent = `No ${primaryTenor} prints for ${issuer} match the current filters.`;
      emptyEl.classList.remove("hidden");
      renderTvTape([], { multiTenor: false, activeTenors: [primaryTenor] });
      return;
    }

    const barByTime = new Map(bars.map((b, i) => [b.time, { ...b, prev: i > 0 ? bars[i - 1] : null }]));
    const calendarDates = buildTradingCalendar(bars[0].time, getMarketEndDate(), bars.map((b) => b.time));
    const hasGaps = bars.length < calendarDates.length;
    tvLastBarCount = calendarDates.length;

    tvMainChart = createTvChartInstance(canvas, {
      isIntraday: false,
      scaleMode: tv.singleScale,
      showVol: tv.showVol,
    });

    if (tv.style === "candles") {
      const mainSeries = tvMainChart.addCandlestickSeries({
        upColor: "#f43f5e",
        downColor: "#10b981",
        borderUpColor: "#f43f5e",
        borderDownColor: "#10b981",
        wickUpColor: "#f43f5e",
        wickDownColor: "#10b981",
        title: primaryTenor,
      });
      mainSeries.setData(
        calendarDates.map((d) => {
          const b = barByTime.get(d);
          return b
            ? { time: d, open: b.open, high: b.high, low: b.low, close: b.close }
            : { time: d };
        })
      );
    } else if (tv.style === "bars") {
      const mainSeries = tvMainChart.addBarSeries({
        upColor: "#f43f5e",
        downColor: "#10b981",
        thinBars: false,
        title: primaryTenor,
      });
      mainSeries.setData(
        calendarDates.map((d) => {
          const b = barByTime.get(d);
          return b
            ? { time: d, open: b.open, high: b.high, low: b.low, close: b.close }
            : { time: d };
        })
      );
    } else if (tv.style === "area") {
      const mainSeries = tvMainChart.addAreaSeries({
        lineColor: TV_TENOR_COLORS[primaryTenor] || "#3b82f6",
        topColor: hexToRgba(TV_TENOR_COLORS[primaryTenor] || "#3b82f6", 0.28),
        bottomColor: hexToRgba(TV_TENOR_COLORS[primaryTenor] || "#3b82f6", 0.0),
        lineWidth: 2,
        pointMarkersVisible: hasGaps,
        pointMarkersRadius: isMobileViewport() ? 2.5 : 3,
        title: primaryTenor,
      });
      mainSeries.setData(
        calendarDates.map((d) => {
          const b = barByTime.get(d);
          return b ? { time: d, value: b.med } : { time: d };
        })
      );
    } else {
      const mainSeries = tvMainChart.addLineSeries({
        color: TV_TENOR_COLORS[primaryTenor] || "#3b82f6",
        lineWidth: 2,
        pointMarkersVisible: hasGaps,
        pointMarkersRadius: isMobileViewport() ? 2.5 : 3,
        title: primaryTenor,
      });
      mainSeries.setData(
        calendarDates.map((d) => {
          const b = barByTime.get(d);
          return b ? { time: d, value: b.med } : { time: d };
        })
      );
    }

    const ma5Map = new Map();
    if (tv.ma5) {
      const ma5Pts = computeSmaSeries(bars, 5);
      if (ma5Pts.length) {
        const s = tvMainChart.addLineSeries({
          color: "#06b6d4",
          lineWidth: 1.6,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
        });
        s.setData(ma5Pts);
        for (const p of ma5Pts) ma5Map.set(p.time, p.value);
      }
    }

    const ma20Map = new Map();
    if (tv.ma20) {
      const ma20Pts = computeSmaSeries(bars, 20);
      if (ma20Pts.length) {
        const s = tvMainChart.addLineSeries({
          color: "#f59e0b",
          lineWidth: 1.6,
          priceLineVisible: false,
          lastValueVisible: false,
          crosshairMarkerVisible: false,
        });
        s.setData(ma20Pts);
        for (const p of ma20Pts) ma20Map.set(p.time, p.value);
      }
    }

    if (tv.showVol) {
      const vSer = tvMainChart.addHistogramSeries({
        priceFormat: { type: "custom", formatter: (v) => `$${v.toFixed(1)}M` },
        priceScaleId: "vol",
        lastValueVisible: false,
        priceLineVisible: false,
      });
      tvMainChart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.80, bottom: 0 } });
      vSer.setData(
        calendarDates.map((d) => {
          const b = barByTime.get(d);
          return b && b.volM > 0
            ? {
                time: d,
                value: b.volM,
                color: b.close >= b.open ? "rgba(244, 63, 94, 0.38)" : "rgba(16, 185, 129, 0.38)",
              }
            : { time: d };
        })
      );
    }

    applyTvDateRange(tvMainChart, calendarDates);

    const lastBar = { ...bars[bars.length - 1], prev: bars.length > 1 ? bars[bars.length - 2] : null };

    const renderSingleLegend = (b, emptyDate = null) => {
      const titleRow = `<div class="tv-ohlc-row tv-ohlc-title">
          <strong>${escapeHtml(issuer)} · ${escapeHtml(primaryTenor)}</strong>
          ${themeBadgeHtml(themeInfo)}
          <span class="badge ${latestQuality.tierCls}">${escapeHtml(latestQuality.tier)}</span>
          <span class="tv-metric-note">${escapeHtml(metricTag)}</span>
        </div>`;
      if (emptyDate) {
        legendEl.innerHTML = `${titleRow}<div class="tv-ohlc-row">
          <span>${escapeHtml(emptyDate)}</span>
          <span class="tv-no-trades">No trades (0 contracts) · Vol: $0.0M (0p)</span>
          <span class="tv-metric-note">Last trade: ${escapeHtml(lastBar.time)} (${tvFormatVal(lastBar.close)})</span>
        </div>`;
        return;
      }
      if (!b) return;
      const chg = b.prev ? b.close - b.prev.close : b.close - b.open;
      const chgCls = chg > 0.05 ? "delta-up" : chg < -0.05 ? "delta-down" : "delta-flat";
      const sign = chg >= 0 ? "+" : "";
      const ma5Txt = ma5Map.has(b.time) ? `<span class="tv-ma5">MA5: ${tvFormatVal(ma5Map.get(b.time))}</span>` : "";
      const ma20Txt = ma20Map.has(b.time) ? `<span class="tv-ma20">MA20: ${tvFormatVal(ma20Map.get(b.time))}</span>` : "";
      legendEl.innerHTML = `${titleRow}<div class="tv-ohlc-row">
          <span>${escapeHtml(b.time)}</span>
          <span>O: <b>${tvFormatVal(b.open)}</b></span>
          <span>H: <b>${tvFormatVal(b.high)}</b></span>
          <span>L: <b>${tvFormatVal(b.low)}</b></span>
          <span>C: <b>${tvFormatVal(b.close)}</b></span>
          <span>Med: <b>${tvFormatVal(b.med)}</b></span>
          <span class="${chgCls}">${sign}${tv.metric === "pd" ? `${fmtNum(chg, 1)}%` : `${fmtNum(chg, 1)} bps`}</span>
          <span>Vol: $${fmtNum(b.volM, 1)}M (${b.count}p)</span>
          ${ma5Txt}${ma20Txt}
        </div>`;
    };

    renderSingleLegend(lastBar, null);

    tvMainChart.subscribeCrosshairMove((param) => {
      if (!param || !param.time) {
        renderSingleLegend(lastBar, null);
        return;
      }
      const dStr = String(param.time);
      const hit = barByTime.get(dStr);
      if (hit) renderSingleLegend(hit, null);
      else renderSingleLegend(null, dStr);
    });

    renderTvTape(filterRowsByTvRange(issuerTenorRows), { multiTenor: false, activeTenors: [primaryTenor] });
  }

  function renderTvCompare(filteredRows) {
    const canvas = el("tvMainCanvas");
    const emptyEl = el("tvMainEmpty");
    const legendEl = el("tvMainLegend");
    const tv = state.tv;

    if (state.selectedIssuers.size === 0) {
      canvas.classList.add("hidden");
      legendEl.innerHTML = "";
      emptyEl.textContent = "Select at least one issuer in the sidebar watchlist.";
      emptyEl.classList.remove("hidden");
      renderTvTape([], { multiTenor: false, activeTenors: [tv.tenor] });
      return;
    }

    const tenorRows = filteredRows.filter((r) => r.tenor === tv.tenor);
    if (!tenorRows.length) {
      canvas.classList.add("hidden");
      legendEl.innerHTML = "";
      emptyEl.textContent = `No ${tv.tenor} prints match the current watchlist and filters.`;
      emptyEl.classList.remove("hidden");
      renderTvTape([], { multiTenor: false, activeTenors: [tv.tenor] });
      return;
    }

    canvas.classList.remove("hidden");
    emptyEl.classList.add("hidden");

    const isIntraday1D = tv.range === "1D";
    const plotRows = isIntraday1D ? filterRowsByTvRange(tenorRows) : tenorRows;

    const byIssuer = new Map();
    for (const r of plotRows) {
      if (!byIssuer.has(r.issuer)) byIssuer.set(r.issuer, []);
      byIssuer.get(r.issuer).push(r);
    }
    const sortedIssuers = [...byIssuer.keys()].sort((a, b) => a.localeCompare(b));

    tvMainChart = createTvChartInstance(canvas, {
      isIntraday: isIntraday1D,
      scaleMode: tv.compareScale,
      showVol: tv.showVol,
    });

    const chipEntries = [];
    const volAgg = new Map();
    const dateSet = new Set();

    if (isIntraday1D) {
      sortedIssuers.forEach((issuer, idx) => {
        const col = TV_PALETTE[idx % TV_PALETTE.length];
        const muted = tv.hiddenIssuers.has(issuer);
        const valByTime = new Map();
        const { points, metaByTime } = buildUniqueTimePoints(byIssuer.get(issuer), tv.tenor);
        if (!points.length) return;
        const latestVal = points[points.length - 1].value;
        for (const p of points) {
          valByTime.set(p.time, p.value);
          const m = metaByTime.get(p.time);
          if (!muted && m && m.notionalM > 0) {
            volAgg.set(p.time, (volAgg.get(p.time) || 0) + m.notionalM);
          }
        }
        if (!muted) {
          const ser = tvMainChart.addLineSeries({
            color: col,
            lineWidth: 2,
            pointMarkersVisible: true,
            pointMarkersRadius: isMobileViewport() ? 3 : 3.8,
            priceLineVisible: false,
            lastValueVisible: false,
          });
          ser.setData(points);
        }
        chipEntries.push({ issuer, col, muted, latestVal, valByTime });
      });

      if (tv.showVol && volAgg.size) {
        const vKeys = [...volAgg.keys()].sort((a, b) => a - b);
        const vSer = tvMainChart.addHistogramSeries({
          priceFormat: { type: "custom", formatter: (v) => `$${v.toFixed(1)}M` },
          priceScaleId: "vol",
          lastValueVisible: false,
          priceLineVisible: false,
        });
        tvMainChart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
        vSer.setData(vKeys.map((k) => ({ time: k, value: Number(volAgg.get(k).toFixed(2)), color: "rgba(59, 130, 246, 0.25)" })));
      }

      tvMainChart.timeScale().fitContent();
    } else {
      const prepared = [];
      let earliestDate = "";
      sortedIssuers.forEach((issuer, idx) => {
        const col = TV_PALETTE[idx % TV_PALETTE.length];
        const muted = tv.hiddenIssuers.has(issuer);
        const themeInfo = classifyIssuerTheme(issuer);
        const bars = buildDailyBars(byIssuer.get(issuer), tv.tenor, themeInfo.recovery);
        if (!bars.length) return;
        if (!earliestDate || bars[0].time < earliestDate) earliestDate = bars[0].time;
        const valByTime = new Map();
        for (const b of bars) {
          valByTime.set(b.time, b.med);
          dateSet.add(b.time);
          if (!muted) volAgg.set(b.time, (volAgg.get(b.time) || 0) + b.volM);
        }
        prepared.push({
          issuer,
          col,
          muted,
          bars,
          valByTime,
          latestVal: bars[bars.length - 1].med,
        });
      });

      const calendarDates = buildTradingCalendar(earliestDate, getMarketEndDate(), [...dateSet]);
      for (const item of prepared) {
        if (!item.muted) {
          const hasGaps = item.bars.length < calendarDates.length;
          const ser = tvMainChart.addLineSeries({
            color: item.col,
            lineWidth: 2,
            pointMarkersVisible: hasGaps,
            pointMarkersRadius: isMobileViewport() ? 2.2 : 2.5,
            priceLineVisible: false,
            lastValueVisible: false,
          });
          ser.setData(
            calendarDates.map((d) =>
              item.valByTime.has(d) ? { time: d, value: item.valByTime.get(d) } : { time: d }
            )
          );
        }
        chipEntries.push({
          issuer: item.issuer,
          col: item.col,
          muted: item.muted,
          latestVal: item.latestVal,
          valByTime: item.valByTime,
        });
      }

      if (tv.showVol && volAgg.size) {
        const vSer = tvMainChart.addHistogramSeries({
          priceFormat: { type: "custom", formatter: (v) => `$${v.toFixed(1)}M` },
          priceScaleId: "vol",
          lastValueVisible: false,
          priceLineVisible: false,
        });
        tvMainChart.priceScale("vol").applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
        vSer.setData(
          calendarDates.map((d) => {
            const v = volAgg.get(d) || 0;
            return v > 0
              ? { time: d, value: Number(v.toFixed(2)), color: "rgba(59, 130, 246, 0.25)" }
              : { time: d };
          })
        );
      }

      applyTvDateRange(tvMainChart, calendarDates);
    }

    const renderChips = (timeKey = null) => {
      legendEl.innerHTML = `<div class="tv-chip-grid">${chipEntries
        .map((c) => {
          const v = timeKey !== null ? c.valByTime.get(timeKey) : c.latestVal;
          return `<span class="tv-chip ${c.muted ? "muted" : ""}" data-cmp-issuer="${escapeHtml(c.issuer)}" title="Click to show/hide ${escapeHtml(c.issuer)}">
            <span class="tv-dot" style="background:${c.col}"></span>
            <span class="tv-chip-name">${escapeHtml(c.issuer)}</span>
            <span class="tv-chip-val">${tvFormatVal(v)}</span>
            <button type="button" class="tv-chip-focus" data-focus-issuer="${escapeHtml(c.issuer)}" title="Open OHLC view for ${escapeHtml(c.issuer)}">⤢</button>
          </span>`;
        })
        .join("")}</div>`;
    };

    renderChips(null);

    tvMainChart.subscribeCrosshairMove((param) => {
      if (!param || param.time === undefined || param.time === null) {
        renderChips(null);
        return;
      }
      const tk = isIntraday1D ? param.time : String(param.time);
      legendEl.querySelectorAll(".tv-chip").forEach((chipEl, i) => {
        const entry = chipEntries[i];
        const valEl = chipEl.querySelector(".tv-chip-val");
        if (entry && valEl) valEl.textContent = tvFormatVal(entry.valByTime.get(tk));
      });
    });

    renderTvTape(filterRowsByTvRange(tenorRows), { multiTenor: false, activeTenors: [tv.tenor] });
  }

  function renderTrends(filteredRows) {
    destroyTvCharts();
    syncTvToolbarUI();

    if (!window.LightweightCharts) {
      el("tvMainCanvas").classList.add("hidden");
      el("tvMainEmpty").textContent = "TradingView Lightweight Charts library failed to load.";
      el("tvMainEmpty").classList.remove("hidden");
      return;
    }

    if (state.tv.mode === "single") {
      renderTvSingle(state.cleanRows || []);
    } else {
      renderTvCompare(filteredRows);
    }
  }

  function openIssuerInTvChart(issuer, tenor = null) {
    if (!issuer) return;
    state.tv.mode = "single";
    state.tv.focusIssuer = issuer;
    if (tenor && TENOR_ORDER.includes(tenor)) {
      state.tv.tenor = tenor;
      state.tv.tenors = new Set([tenor]);
    } else {
      const counts = new Map();
      for (const r of state.cleanRows || []) {
        if (r.issuer === issuer && TENOR_ORDER.includes(r.tenor)) {
          counts.set(r.tenor, (counts.get(r.tenor) || 0) + 1);
        }
      }
      const hasCurrent = [...state.tv.tenors].some((t) => counts.has(t));
      if (!hasCurrent && counts.size > 0) {
        const pick = counts.has("5Y")
          ? "5Y"
          : [...counts.entries()].sort((a, b) => b[1] - a[1])[0][0];
        state.tv.tenor = pick;
        state.tv.tenors = new Set([pick]);
      }
    }
    switchTab("trends");
    el("mainScroll")?.scrollTo({ top: 0, behavior: "smooth" });
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function renderSparkline(points, cardIdx) {
    if (!points || !points.length) {
      return `<div class="sparkline-empty">No daily series in window</div>`;
    }

    if (points.length === 1) {
      const p = points[0];
      const lbl = `${fmtShortDate(p.date)}: ${fmtNum(p.value, 1)} bps (${p.count} ${p.count === 1 ? "print" : "prints"})`;
      return `<div class="sparkline-wrap sparkline-single">
        <div class="sparkline-header">
          <span class="spark-label">1 trading day · ${escapeHtml(lbl)}</span>
        </div>
        <div class="sparkline-canvas">
          <svg class="sparkline-svg" viewBox="0 0 240 56" preserveAspectRatio="none" role="img" aria-label="${escapeHtml(lbl)}">
            <line x1="6" y1="28" x2="234" y2="28" stroke="var(--border)" stroke-width="1" stroke-dasharray="3 3" />
            <circle cx="120" cy="28" r="3.5" fill="var(--accent)" />
          </svg>
        </div>
      </div>`;
    }

    const w = 240;
    const h = 56;
    const padX = 6;
    const padY = 6;
    const values = points.map((p) => p.value);
    const min = Math.min(...values);
    const max = Math.max(...values);
    const isFlat = Math.abs(max - min) < 1e-9;

    const coords = points.map((p, idx) => {
      const x = padX + (idx / (points.length - 1)) * (w - 2 * padX);
      const y = isFlat ? h / 2 : h - padY - ((p.value - min) / (max - min)) * (h - 2 * padY);
      p._x = x;
      p._y = y;
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    });

    const firstVal = values[0];
    const lastVal = values[values.length - 1];
    const stroke =
      lastVal - firstVal > 0.05
        ? "var(--danger)"
        : lastVal - firstVal < -0.05
        ? "var(--success)"
        : "var(--accent)";

    const gradId = `sparkGrad-${cardIdx}`;
    const lastPt = points[points.length - 1];
    const firstDate = fmtShortDate(points[0].date);
    const lastDate = fmtShortDate(lastPt.date);
    const defLabel = `${points.length}d daily median · ${firstDate}–${lastDate}`;
    const defRange = `${fmtNum(min, 0)}–${fmtNum(max, 0)} bps`;
    const areaPts = `${padX},${h - padY} ${coords.join(" ")} ${(w - padX).toFixed(1)},${h - padY}`;

    return `<div class="sparkline-wrap" data-spark-idx="${cardIdx}">
      <div class="sparkline-header">
        <span class="spark-label" data-default="${escapeHtml(defLabel)}">${escapeHtml(defLabel)}</span>
        <span class="spark-range" data-default="${escapeHtml(defRange)}">${escapeHtml(defRange)}</span>
      </div>
      <div class="sparkline-canvas">
        <svg class="sparkline-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="${escapeHtml(defLabel)} (${escapeHtml(defRange)})">
          <defs>
            <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="${stroke}" stop-opacity="0.22" />
              <stop offset="100%" stop-color="${stroke}" stop-opacity="0" />
            </linearGradient>
          </defs>
          <line x1="${padX}" y1="${padY}" x2="${w - padX}" y2="${padY}" stroke="var(--border)" stroke-width="0.8" stroke-dasharray="2 3" opacity="0.7" />
          <line x1="${padX}" y1="${h - padY}" x2="${w - padX}" y2="${h - padY}" stroke="var(--border)" stroke-width="0.8" stroke-dasharray="2 3" opacity="0.7" />
          <polygon fill="url(#${gradId})" points="${areaPts}" />
          <polyline fill="none" stroke="${stroke}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" points="${coords.join(" ")}" />
          <circle cx="${lastPt._x.toFixed(1)}" cy="${lastPt._y.toFixed(1)}" r="2.6" fill="${stroke}" />
          <line class="spark-guide" x1="0" y1="${padY}" x2="0" y2="${h - padY}" />
          <circle class="spark-dot" cx="0" cy="0" r="3.6" fill="${stroke}" stroke="var(--bg-card)" stroke-width="1.5" />
        </svg>
        <div class="spark-tooltip" aria-hidden="true"></div>
      </div>
    </div>`;
  }

  function badgeHtml(issuer) {
    const badges = [];
    if (isCoreAiIssuer(issuer)) badges.push(`<span class="badge badge-core">Core AI</span>`);
    if (state.top10Worst.has(issuer)) badges.push(`<span class="badge badge-worst">Top 10 Worst</span>`);
    if (!badges.length) badges.push(`<span class="badge badge-custom">Custom</span>`);
    return badges.join("");
  }

  function badgeText(issuer) {
    const tags = [];
    if (isCoreAiIssuer(issuer)) tags.push("Core AI");
    if (state.top10Worst.has(issuer)) tags.push("Top 10 Worst");
    return tags.length ? tags.join(" · ") : "Custom";
  }

  function renderGrid(filteredRows) {
    const gridEl = el("cardsGrid");
    const emptyEl = el("gridEmpty");
    const tableHead = el("summaryTableHead");
    const tableBody = el("summaryTableBody");

    if (filteredRows.length === 0) {
      gridEl.innerHTML = "";
      emptyEl.textContent = "No prints match the current watchlist and filters.";
      emptyEl.classList.remove("hidden");
      tableHead.innerHTML = "";
      tableBody.innerHTML = "";
      state.tableRows = [];
      return;
    }

    const tenorChoice = el("primaryTenor").value;
    const priceMode = el("priceMode").value;
    const sortBy = el("sortGrid").value;
    const colsPerRow = Number(el("cardsPerRow").value) || 3;
    el("cardsPerRowVal").textContent = String(colsPerRow);
    gridEl.style.setProperty("--cols", String(colsPerRow));

    // Build latest print per (issuer, tenor) across all filteredRows for curve strip & summary table
    const latestByIssuerTenor = new Map();
    const issuerMeta = new Map();
    const availTenorSet = new Set();

    for (const r of filteredRows) {
      if (TENOR_ORDER.includes(r.tenor)) availTenorSet.add(r.tenor);

      if (!latestByIssuerTenor.has(r.issuer)) latestByIssuerTenor.set(r.issuer, new Map());
      const tm = latestByIssuerTenor.get(r.issuer);
      const prev = tm.get(r.tenor);
      if (!prev || r.ts >= prev.ts) tm.set(r.tenor, r);

      const m = issuerMeta.get(r.issuer) || { lastTs: -Infinity, count: 0, coupon: null, lastSpread: null };
      m.count += 1;
      if (r.ts >= m.lastTs) {
        m.lastTs = r.ts;
        m.coupon = r.coupon;
        m.lastSpread = r.spread;
      }
      issuerMeta.set(r.issuer, m);
    }

    const availTenors = TENOR_ORDER.filter((t) => availTenorSet.has(t));
    const viewRows = tenorChoice === "ALL" ? filteredRows : filteredRows.filter((r) => r.tenor === tenorChoice);

    if (viewRows.length === 0) {
      gridEl.innerHTML = "";
      emptyEl.textContent = `No prints found for ${tenorChoice}.`;
      emptyEl.classList.remove("hidden");
    } else {
      emptyEl.classList.add("hidden");

      const byIssuer = new Map();
      for (const r of viewRows) {
        if (!byIssuer.has(r.issuer)) byIssuer.set(r.issuer, []);
        byIssuer.get(r.issuer).push(r);
      }

      const cards = [];
      for (const [issuer, grp] of byIssuer.entries()) {
        grp.sort((a, b) => a.ts - b.ts);
        const dailyMap = new Map();
        for (const r of grp) {
          if (!dailyMap.has(r.date)) dailyMap.set(r.date, []);
          dailyMap.get(r.date).push(r.spread);
        }
        const sortedDays = [...dailyMap.keys()].sort();
        const dailyMedians = sortedDays.map((d) => median(dailyMap.get(d)));

        const lastRow = grp[grp.length - 1];
        const headline = priceMode === "latest" ? lastRow.spread : dailyMedians[dailyMedians.length - 1];
        const prevDay = dailyMedians.length >= 2 ? dailyMedians[dailyMedians.length - 2] : NaN;
        const delta = Number.isFinite(prevDay) ? headline - prevDay : NaN;
        const sparkPoints = sortedDays.slice(-15).map((d) => {
          const vals = dailyMap.get(d);
          return { date: d, value: median(vals), count: vals.length };
        });

        const tm = latestByIssuerTenor.get(issuer) || new Map();
        const themeInfo = classifyIssuerTheme(issuer);
        const stripParts = [];
        const pdStripParts = [];
        for (const t of availTenors) {
          const entry = tm.get(t);
          if (entry) {
            stripParts.push(`${t}: ${fmtNum(entry.spread, 0)}`);
            const pd = computeImpliedDefaultPct(entry.spread, t, themeInfo.recovery, entry.effRec);
            if (pd !== null) {
              const pdTxt = pd > 0 && pd < 0.05 ? "<0.1%" : `${fmtNum(pd, 1)}%`;
              pdStripParts.push(`${t}: ${pdTxt}`);
            }
          }
        }
        const refEntry = tm.get("5Y") || lastRow;
        const qualityInfo = classifyTier(refEntry ? refEntry.spread : NaN);
        const cardPufNote = fmtDistressedPufNote(lastRow.puf, lastRow.effRec);

        cards.push({
          issuer,
          headline,
          delta,
          sparkPoints,
          lastTs: lastRow.ts,
          coupon: lastRow.coupon,
          effCoupon: lastRow.effCoupon,
          pufNote: cardPufNote,
          source: lastRow.source,
          tenor: lastRow.tenor,
          trades: grp.length,
          strip: stripParts.join(" · "),
          pdStrip: pdStripParts.join(" · "),
          themeInfo,
          qualityInfo,
        });
      }

      if (sortBy === "spread_desc") cards.sort((a, b) => b.headline - a.headline);
      else if (sortBy === "spread_asc") cards.sort((a, b) => a.headline - b.headline);
      else if (sortBy === "recent") cards.sort((a, b) => b.lastTs - a.lastTs);
      else cards.sort((a, b) => a.issuer.localeCompare(b.issuer));

      state.sparkCards = cards.map((c) => c.sparkPoints);

      gridEl.innerHTML = cards
        .map((item, idx) => {
          let deltaHtml = "";
          if (Number.isFinite(item.delta)) {
            const cls = item.delta > 0.05 ? "delta-up" : item.delta < -0.05 ? "delta-down" : "delta-flat";
            const sign = item.delta >= 0 ? "+" : "";
            deltaHtml = `<span class="card-delta ${cls}">${sign}${fmtNum(item.delta, 1)} bps</span>`;
          }
          const cpnTxt = item.coupon !== null ? `${item.coupon.toFixed(0)}bp cpn` : item.effCoupon !== null && item.effCoupon !== undefined ? `${item.effCoupon.toFixed(0)}bp cpn*` : "n/a cpn";
          const overrideSuffix = item.themeInfo.hasRecoveryOverride
            ? ` (Issuer Debt-Stack Override; sector default ${item.themeInfo.sectorRecoveryPct}%)`
            : "";
          const cardBadges = [
            themeBadgeHtml(item.themeInfo, { title: `Assumed Recovery: ${item.themeInfo.recoveryPct}%${item.themeInfo.isSub ? " (Subordinated)" : overrideSuffix}` }),
            `<span class="badge ${item.qualityInfo.tierCls}">${escapeHtml(item.qualityInfo.tier)}</span>`,
          ];
          if (isCoreAiIssuer(item.issuer)) cardBadges.push(`<span class="badge badge-core">Core AI</span>`);
          if (state.top10Worst.has(item.issuer)) cardBadges.push(`<span class="badge badge-worst">Top 10 Worst</span>`);
          return `<article class="spread-card">
            <div class="card-top">
              <div class="card-title"><button type="button" class="chart-jump-btn" data-chart-issuer="${escapeHtml(item.issuer)}" data-chart-tenor="${escapeHtml(item.tenor)}" title="Open in TradingView Chart">📈</button>${escapeHtml(item.issuer)} (${escapeHtml(item.tenor)})</div>
              <div class="badge-group">${cardBadges.join("")}</div>
            </div>
            <div class="card-metric-row">
              <span class="card-spread">${fmtNum(item.headline, 1)} bps</span>
              ${deltaHtml}
            </div>
            ${renderSparkline(item.sparkPoints, idx)}
            <div class="card-meta">Last: ${fmtLocalDateTime(item.lastTs)} · ${cpnTxt} · ${item.trades} prints <span class="nowrap">(${escapeHtml(sourceLabel(item.source))})</span>${item.pufNote ? ` · <span class="nowrap">${escapeHtml(item.pufNote)}</span>` : ""}</div>
            ${item.strip ? `<div class="card-strip">Curve (bps): ${escapeHtml(item.strip)}</div>` : ""}
            ${item.pdStrip ? `<div class="card-strip card-strip-pd">Default % (${item.themeInfo.recoveryPct}% rec): ${escapeHtml(item.pdStrip)}</div>` : ""}
          </article>`;
        })
        .join("");
    }

    // Build summary table rows
    const tableRows = [];
    for (const [issuer, meta] of issuerMeta.entries()) {
      const tm = latestByIssuerTenor.get(issuer) || new Map();
      const themeInfo = classifyIssuerTheme(issuer);
      const row = {
        issuer,
        group: badgeText(issuer),
        ...themeInfo,
        coupon_bps: meta.coupon !== null ? Number(meta.coupon.toFixed(1)) : null,
        total_prints: meta.count,
        last_trade_ts: meta.lastTs,
        last_trade: fmtLocalDateTime(meta.lastTs, { withYear: true }),
      };
      for (const t of availTenors) {
        const entry = tm.get(t);
        row[t] = entry ? Number(entry.spread.toFixed(1)) : null;
        row[`pd_${t}`] = computeImpliedDefaultPct(row[t], t, themeInfo.recovery, entry ? entry.effRec : null);
      }
      const refSpread = row["5Y"] !== undefined && row["5Y"] !== null ? row["5Y"] : meta.lastSpread;
      Object.assign(row, classifyTier(refSpread));
      tableRows.push(row);
    }

    state.tableRows = tableRows;
    state.tableTenors = availTenors;
    if (state.tableSort.col === "5Y" && !availTenors.includes("5Y") && availTenors.length) {
      state.tableSort.col = availTenors[0];
    }
    renderSummaryTable();
  }

  function renderSummaryTable() {
    const { tableRows, tableTenors, tableSort } = state;
    const metricMode = el("gridMetricMode")?.value || "both";
    const cols = [
      { key: "issuer", label: "Issuer", num: false, cls: "issuer-col" },
      { key: "theme", label: "Theme", num: false },
      { key: "ufroFlagRank", label: "Data Flags", num: false, cls: "ufro-flags-col", title: DATA_FLAGS_HEADER_TITLE },
      { key: "tierRank", label: "Quality", num: false },
      ...(metricMode !== "pd"
        ? tableTenors.map((t) => ({ key: t, label: metricMode === "both" ? `${t} bps` : t, num: true, kind: "spread" }))
        : []),
      ...(metricMode !== "spread"
        ? [
            { key: "recoveryPct", label: "Rec %", num: true, cls: "rec-col", kind: "rec" },
            ...tableTenors.map((t) => ({ key: `pd_${t}`, label: `${t} Def %`, num: true, cls: "pd-col", kind: "pd" })),
          ]
        : []),
      { key: "coupon_bps", label: "Coupon (bps)", num: true },
      { key: "total_prints", label: "Prints", num: true },
      { key: "last_trade_ts", label: "Last Trade", num: false },
    ];

    const sorted = [...tableRows].sort((a, b) => {
      const va = a[tableSort.col];
      const vb = b[tableSort.col];
      const aNull = va === null || va === undefined || (typeof va === "number" && !Number.isFinite(va));
      const bNull = vb === null || vb === undefined || (typeof vb === "number" && !Number.isFinite(vb));
      if (aNull && bNull) return a.issuer.localeCompare(b.issuer);
      if (aNull) return 1;
      if (bNull) return -1;
      if (typeof va === "string" && typeof vb === "string") {
        return tableSort.asc ? va.localeCompare(vb) : vb.localeCompare(va);
      }
      if (va === vb) return a.issuer.localeCompare(b.issuer);
      return tableSort.asc ? va - vb : vb - va;
    });

    el("summaryTableHead").innerHTML = `<tr>${cols
      .map((c) => {
        const arrow = tableSort.col === c.key ? (tableSort.asc ? " ▲" : " ▼") : "";
        const thCls = [c.num ? "num" : "", c.cls || ""].filter(Boolean).join(" ");
        return `<th class="${thCls}" data-sort="${escapeHtml(c.key)}">${escapeHtml(c.label)}${arrow}</th>`;
      })
      .join("")}</tr>`;

    el("summaryTableBody").innerHTML = sorted
      .map((r) => {
        const cells = cols.map((c) => {
          if (c.key === "issuer") return `<td class="issuer-col"><div class="issuer-cell-wrap"><button type="button" class="chart-jump-btn" data-chart-issuer="${escapeHtml(r.issuer)}" title="Open ${escapeHtml(r.issuer)} in TradingView Chart">📈</button><span>${escapeHtml(r.issuer)}</span></div></td>`;
          if (c.key === "theme") {
            return `<td>${themeBadgeHtml(r)}</td>`;
          }
          if (c.key === "tierRank") {
            return `<td><span class="badge ${r.tierCls}">${escapeHtml(r.tier)}</span></td>`;
          }
          if (c.kind === "rec") {
            return `<td class="num rec-col">${r.recoveryPct}%</td>`;
          }
          if (c.kind === "pd") {
            const spKey = c.key.slice(3);
            return `<td class="num pd-col">${fmtPdCell(r[c.key], r[spKey])}</td>`;
          }
          if (c.key === "last_trade_ts") return `<td>${escapeHtml(r.last_trade)}</td>`;
          if (c.num) {
            const val = r[c.key];
            const dec = c.key === "total_prints" || c.key === "coupon_bps" ? 0 : 1;
            return `<td class="num">${val !== null && val !== undefined ? fmtNum(val, dec) : "—"}</td>`;
          }
          return `<td>${escapeHtml(r[c.key])}</td>`;
        });
        return `<tr>${cells.join("")}</tr>`;
      })
      .join("");
  }

  function exportSummaryCsv() {
    if (!state.tableRows.length) return;
    const headers = [
      "Issuer",
      "Theme",
      "Data Flags",
      "Quality",
      "Watchlist Group",
      "Assumed Recovery (%)",
      ...state.tableTenors.map((t) => `${t} Spread (bps)`),
      ...state.tableTenors.map((t) => `${t} Inferred Default (%)`),
      "Coupon (bps)",
      "Prints",
      "Last Trade",
    ];
    const lines = [headers.join(",")];
    for (const r of state.tableRows) {
      const vals = [
        `"${String(r.issuer).replace(/"/g, '""')}"`,
        `"${String(r.theme).replace(/"/g, '""')}"`,
        `"${[r.hasUnpriced ? "Unpriced Print" : "", r.hasAmbigUfro ? "Ambiguous UFRO" : "", r.hasCappedUfro ? "Capped UFRO" : "", r.hasBilateral ? "Bilateral" : "", r.hasChum ? "Chum Bucket" : ""].filter(Boolean).join(" + ")}"`,
        `"${String(r.tier).replace(/"/g, '""')}"`,
        `"${String(r.group).replace(/"/g, '""')}"`,
        r.recoveryPct,
        ...state.tableTenors.map((t) => (r[t] !== null && r[t] !== undefined ? r[t] : "")),
        ...state.tableTenors.map((t) => (r[`pd_${t}`] !== null && r[`pd_${t}`] !== undefined ? r[`pd_${t}`] : "")),
        r.coupon_bps !== null && r.coupon_bps !== undefined ? r.coupon_bps : "",
        r.total_prints,
        `"${r.last_trade}"`,
      ];
      lines.push(vals.join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `dtcc_cds_summary_${state.raw?.meta?.max_date || "latest"}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function classifyTier(spread) {
    if (spread === null || spread === undefined || !Number.isFinite(spread)) {
      return { tier: "N/A", tierCls: "tier-na", tierKey: "na", tierRank: 0 };
    }
    if (spread < 100) return { tier: "IG", tierCls: "tier-ig", tierKey: "ig", tierRank: 1 };
    if (spread < 350) return { tier: "Crossover", tierCls: "tier-xo", tierKey: "xo", tierRank: 2 };
    if (spread < 1000) return { tier: "High Yield", tierCls: "tier-hy", tierKey: "hy", tierRank: 3 };
    return { tier: "Distressed", tierCls: "tier-dist", tierKey: "dist", tierRank: 4 };
  }

  function ufroFlagsCellHtml(r) {
    const total = Math.max(0, r.total_prints || 0);
    const fmtSubBreakdown = (parentKey) => {
      const sc = r.subflagCounts;
      if (!sc || !sc.size) return "";
      const prefix = `${parentKey}:`;
      const parts = [];
      for (const [k, v] of sc.entries()) {
        if (k.startsWith(prefix) && v > 0) parts.push(`${getSubflagLabel(k)}: ${v.toLocaleString()}`);
      }
      return parts.length ? ` — ${parts.join(", ")}` : "";
    };
    const fmtTip = (label, inView, rawTotal, parentKey = "") => {
      if (inView > 0) {
        const pct = total > 0 ? Math.round((inView / total) * 100) : 0;
        const subTxt = parentKey ? fmtSubBreakdown(parentKey) : "";
        return `${label}: ${inView.toLocaleString()} of ${total.toLocaleString()} prints in view (${pct}%)${subTxt}`;
      }
      if (rawTotal > 0) {
        return `${label}: 0 in view (${rawTotal.toLocaleString()} hidden by filter)`;
      }
      return `${label}: None in view`;
    };
    const unpTip = fmtTip("Unpriced Prints (lifecycle_unpriced)", r.unpricedCount || 0, r.rawUnpricedCount || 0, "unpriced");
    const ambTip = fmtTip("Ambiguous UFRO", r.ambigUfroCount || 0, r.rawAmbigUfroCount || 0);
    const capTip = fmtTip("Unverified Capped UFRO", r.cappedUfroCount || 0, r.rawCappedUfroCount || 0);
    const bilatTip = fmtTip("Bilateral Action Type (MODI/TERM/EXER/REVI)", r.bilateralCount || 0, r.rawBilateralCount || 0, "bilateral");
    const chumTip = fmtTip("Chum Bucket (Corrupt / Uncalculable)", r.chumCount || 0, r.rawChumCount || 0);
    const flagSvg = `<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path class="ufro-flag-pole" d="M3.25 1.75v12.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path class="ufro-flag-cloth" d="M3.5 2.5h8.25l-1.9 3 1.9 3H3.5z" stroke-linejoin="round"/></svg>`;
    return `<span class="ufro-flags-wrap">
      <span class="ufro-flag-icon${r.hasUnpriced ? " is-active is-flag-unpriced" : ""}" title="${escapeHtml(unpTip)}" aria-label="${escapeHtml(unpTip)}">${flagSvg}</span>
      <span class="ufro-flag-icon${r.hasAmbigUfro ? " is-active" : ""}" title="${escapeHtml(ambTip)}" aria-label="${escapeHtml(ambTip)}">${flagSvg}</span>
      <span class="ufro-flag-icon${r.hasCappedUfro ? " is-active is-flag-capped" : ""}" title="${escapeHtml(capTip)}" aria-label="${escapeHtml(capTip)}">${flagSvg}</span>
      <span class="ufro-flag-icon${r.hasBilateral ? " is-active is-flag-bilateral" : ""}" title="${escapeHtml(bilatTip)}" aria-label="${escapeHtml(bilatTip)}">${flagSvg}</span>
      <span class="ufro-flag-icon${r.hasChum ? " is-active is-flag-chum" : ""}" title="${escapeHtml(chumTip)}" aria-label="${escapeHtml(chumTip)}">${flagSvg}</span>
    </span>`;
  }

  const DB_QUALITY_OPTS = [
    { key: "ig", label: "IG (< 100 bps)", cls: "tier-ig" },
    { key: "xo", label: "Crossover (100–350 bps)", cls: "tier-xo" },
    { key: "hy", label: "High Yield (350–1,000 bps)", cls: "tier-hy" },
    { key: "dist", label: "Distressed (> 1,000 bps)", cls: "tier-dist" },
  ];
  const DB_TENOR_OPTS = [...TENOR_ORDER, "Other"];
  const DB_SOURCE_OPTS = [
    "direct_spread",
    "direct_bps",
    "clean_price",
    "ufro_signed",
    "ufro_unambiguous",
    "ufro_anchored",
    "ufro_prior",
    "ufro_capped_verified",
    "ufro_ambiguous",
    "low_confidence_capped",
    "ufro_capped_block_outlier",
    "ufro_capped_unanchored",
    "bilateral_action",
    "lifecycle_unpriced",
    "chum_bucket",
  ];
  const DB_MULTI_META = {
    groupings: { trigger: "dbMsGroupingsTrigger", summary: "dbMsGroupingsSummary", menu: "dbMsGroupingsMenu", list: "dbMsGroupingsList", allLabel: "All Groupings" },
    quality: { trigger: "dbMsQualityTrigger", summary: "dbMsQualitySummary", menu: "dbMsQualityMenu", list: "dbMsQualityList", allLabel: "All Qualities" },
    tenor: { trigger: "dbMsTenorTrigger", summary: "dbMsTenorSummary", menu: "dbMsTenorMenu", list: "dbMsTenorList", allLabel: "All Tenors" },
    source: { trigger: "dbMsSourceTrigger", summary: "dbMsSourceSummary", menu: "dbMsSourceMenu", list: "dbMsSourceList", allLabel: "All Sources" },
    ufroFlags: { trigger: "dbMsUfroFlagsTrigger", summary: "dbMsUfroFlagsSummary", menu: "dbMsUfroFlagsMenu", list: "dbMsUfroFlagsList", allLabel: "All Prints (Unfiltered)" },
  };

  function buildDbGroupingSets() {
    const gSets = new Map();
    const allRows = state.rows || [];
    const maxDate =
      (state.raw?.dates && state.raw.dates.length
        ? state.raw.dates[state.raw.dates.length - 1]
        : allRows.reduce((m, r) => (r.date > m ? r.date : m), "")) || "";
    const cutoff30 = maxDate
      ? new Date(Date.parse(`${maxDate}T00:00:00Z`) - 30 * 86400000).toISOString().slice(0, 10)
      : "";

    const firstDateByIssuer = new Map();
    const prints30dByIssuer = new Map();
    const vol30dByIssuer = new Map();
    const lastSpreadByIssuer = new Map();
    const lastTsByIssuer = new Map();
    const dm5ByIssuer = new Map();
    const tenorDateByIssuer = new Map();
    const allIssSet = new Set();

    for (const r of allRows) {
      const iss = r.issuer;
      allIssSet.add(iss);
      const prevFirst = firstDateByIssuer.get(iss);
      if (!prevFirst || r.date < prevFirst) firstDateByIssuer.set(iss, r.date);
      if (cutoff30 && r.date >= cutoff30) {
        prints30dByIssuer.set(iss, (prints30dByIssuer.get(iss) || 0) + 1);
        if (r.notionalM > 0) vol30dByIssuer.set(iss, (vol30dByIssuer.get(iss) || 0) + r.notionalM);
      }
      if (isSpreadChartable(r.source, r.spread)) {
        if (r.ts >= (lastTsByIssuer.get(iss) ?? -Infinity)) {
          lastTsByIssuer.set(iss, r.ts);
          lastSpreadByIssuer.set(iss, r.spread);
        }
        let tm = tenorDateByIssuer.get(iss);
        if (!tm) {
          tm = new Map();
          tenorDateByIssuer.set(iss, tm);
        }
        let dm = tm.get(r.tenor);
        if (!dm) {
          dm = new Map();
          tm.set(r.tenor, dm);
        }
        if (!dm.has(r.date)) dm.set(r.date, []);
        dm.get(r.date).push(r.spread);
        if (r.tenor === "5Y") {
          let dm5 = dm5ByIssuer.get(iss);
          if (!dm5) {
            dm5 = new Map();
            dm5ByIssuer.set(iss, dm5);
          }
          if (!dm5.has(r.date)) dm5.set(r.date, []);
          dm5.get(r.date).push(r.spread);
        }
      }
    }

    const coreAiSet = new Set();
    const new30Set = new Set();
    for (const qDef of QUALITY_GROUPING_DEFS) gSets.set(qDef.key, new Set());
    for (const tDef of [...THEME_DEFS, THEME_DEFAULT]) gSets.set(`theme:${tDef.key}`, new Set());

    const worstAnyScores = [];
    for (const iss of allIssSet) {
      if (isCoreAiIssuer(iss)) coreAiSet.add(iss);
      if (cutoff30 && (firstDateByIssuer.get(iss) || "") >= cutoff30) new30Set.add(iss);

      let refSpread = lastSpreadByIssuer.get(iss);
      const dm5 = dm5ByIssuer.get(iss);
      if (dm5 && dm5.size) {
        const sortedD = [...dm5.keys()].sort();
        const m5 = median(dm5.get(sortedD[sortedD.length - 1]));
        if (Number.isFinite(m5)) refSpread = m5;
      }
      const tierKey = classifyTier(refSpread).tierKey;
      const qSet = gSets.get(`quality:${tierKey}`);
      if (qSet) qSet.add(iss);

      const themeKey = classifyIssuerTheme(iss).themeKey;
      const tSet = gSets.get(`theme:${themeKey}`);
      if (tSet) tSet.add(iss);

      const tm = tenorDateByIssuer.get(iss);
      if (tm) {
        let maxVal = -Infinity;
        for (const dm of tm.values()) {
          const sortedD = [...dm.keys()].sort();
          const m = median(dm.get(sortedD[sortedD.length - 1]));
          if (Number.isFinite(m) && m > maxVal) maxVal = m;
        }
        if (Number.isFinite(maxVal)) worstAnyScores.push({ issuer: iss, spread: maxVal });
      }
    }

    worstAnyScores.sort((a, b) => b.spread - a.spread || a.issuer.localeCompare(b.issuer));
    const activeScores = [...prints30dByIssuer.entries()]
      .filter(([, cnt]) => cnt > 0)
      .map(([issuer, cnt]) => ({ issuer, cnt, vol: vol30dByIssuer.get(issuer) || 0 }))
      .sort((a, b) => b.cnt - a.cnt || b.vol - a.vol || a.issuer.localeCompare(b.issuer));

    gSets.set("smart:core_ai", coreAiSet);
    gSets.set("smart:bottom_barrel", new Set(worstAnyScores.slice(0, 25).map((x) => x.issuer)));
    gSets.set("smart:most_active", new Set(activeScores.slice(0, 25).map((x) => x.issuer)));
    gSets.set("smart:new_30d", new30Set);
    state.dbGroupingSets = gSets;
  }

  function setDbFiltersOpen(open) {
    state.dbFiltersOpen = Boolean(open);
    el("dbFiltersCard")?.classList.toggle("is-collapsed", !state.dbFiltersOpen);
    el("dbFiltersToggle")?.setAttribute("aria-expanded", String(state.dbFiltersOpen));
    if (!state.dbFiltersOpen && state.dbOpenMenu) {
      setDbMultiOpen(null);
    }
  }

  function updateDbFiltersSummary() {
    const dbf = getDbFilters();
    let count = 0;
    if (dbf.searchQ) count += 1;
    if (dbf.groupings.size) count += 1;
    if (dbf.qualities.size) count += 1;
    if (dbf.tenors.size) count += 1;
    if (dbf.sources.size) count += 1;
    if (dbf.ufroFlags.size) count += 1;
    if (dbf.maxSpread > 0) count += 1;
    if (dbf.reportedSince) count += 1;
    const rawActionEl = el("dbRawAction");
    if (rawActionEl) rawActionEl.classList.toggle("has-selection", dbf.actionFilter !== "all");
    if (state.dbMode === "raw") {
      if (dbf.actionFilter !== "all") count += 1;
    } else if (dbf.minPrints > 1 || Boolean(dbf.minPrintsWindow)) {
      count += 1;
    }
    const badge = el("dbFiltersActiveBadge");
    if (badge) {
      badge.textContent = `${count} active`;
      badge.classList.toggle("hidden", count === 0);
    }
    el("dbFiltersResetBtn")?.classList.toggle("hidden", count === 0);
  }

  function resetAllDbFilters() {
    const searchEl = el("dbSearch");
    if (searchEl) searchEl.value = "";
    const maxEl = el("dbMaxSpread");
    if (maxEl) maxEl.value = "";
    const sinceEl = el("dbReportedSince");
    if (sinceEl) sinceEl.value = "";
    const actionEl = el("dbRawAction");
    if (actionEl) actionEl.value = "all";
    const minPrintsEl = el("dbMinPrints");
    if (minPrintsEl) minPrintsEl.value = "1";
    const minWinEl = el("dbMinPrintsWindow");
    if (minWinEl) minWinEl.value = "";
    for (const key of Object.keys(state.dbMulti)) {
      state.dbMulti[key].clear();
    }
    renderAllDbMultiDropdowns();
    syncReportedSinceUi();
    syncMinPrintsWindowUi();
    state.dbPage = 1;
    updateDbFiltersSummary();
    renderDatabaseView();
  }

  function setDbMultiOpen(keyOrNull) {
    state.dbOpenMenu = keyOrNull || null;
    for (const [key, meta] of Object.entries(DB_MULTI_META)) {
      const open = state.dbOpenMenu === key;
      const menuEl = el(meta.menu);
      const trigEl = el(meta.trigger);
      menuEl?.classList.toggle("hidden", !open);
      trigEl?.setAttribute("aria-expanded", String(open));
      if (open && menuEl && trigEl) {
        const rect = trigEl.getBoundingClientRect();
        const menuMinW = Math.max(rect.width, 240);
        menuEl.classList.toggle("align-right", rect.left + menuMinW > window.innerWidth - 10);
      } else if (menuEl) {
        menuEl.classList.remove("align-right");
      }
    }
  }

  function getDbFlagSelectionSummary(selSet) {
    const tree = getDynamicDataFlagTree();
    const labels = [];
    const consumed = new Set();
    for (const def of tree) {
      const children = def.children || [];
      if (children.length && (selSet.has(def.key) || children.every((c) => selSet.has(c.key)))) {
        labels.push(def.label);
        consumed.add(def.key);
        for (const c of children) consumed.add(c.key);
      } else if (selSet.has(def.key)) {
        labels.push(def.label);
        consumed.add(def.key);
      } else {
        for (const c of children) {
          if (selSet.has(c.key)) {
            labels.push(c.label);
            consumed.add(c.key);
          }
        }
      }
    }
    for (const k of selSet) {
      if (!consumed.has(k)) labels.push(k.includes(":") ? getSubflagLabel(k) : k);
    }
    return labels;
  }

  function computeDbFlagCounts(dbf = getDbFilters()) {
    const counts = {
      clean: 0,
      unpriced: 0,
      ambig: 0,
      capped: 0,
      bilateral: 0,
      chum: 0,
      sub: new Map(),
    };
    const noFlagDbf = { ...dbf, ufroFlags: new Set() };
    const recordPrint = (source, isCapped, subflags) => {
      const isUnp = isLifecycleUnpriced(source);
      const isAmb = source === "ufro_ambiguous";
      const isCapU = isFlaggedCappedUfro(source, isCapped);
      const isBilat = isBilateralAction(source);
      const isChum = isChumBucket(source);
      const isClean = !isUnp && !isAmb && !isCapU && !isBilat && !isChum;
      if (isClean) counts.clean += 1;
      if (isUnp) counts.unpriced += 1;
      if (isAmb) counts.ambig += 1;
      if (isCapU) counts.capped += 1;
      if (isBilat) counts.bilateral += 1;
      if (isChum) counts.chum += 1;
      if (Array.isArray(subflags) && subflags.length) {
        for (const sf of subflags) {
          counts.sub.set(sf, (counts.sub.get(sf) || 0) + 1);
        }
      }
    };

    if (state.dbMode === "raw" && state.rawPrints) {
      const { dicts, cols, count } = state.rawPrints;
      const dIss = dicts.issuer;
      const dTen = dicts.tenor_bucket;
      const dSrc = dicts.pricing_source;
      const dAct = dicts.action;
      const dEvt = dicts.event_type;
      const dAsset = dicts.asset_name;
      const dUpiU = dicts.upi_underlier;
      const dUid = dicts.underlier_id;
      const dUpi = dicts.upi;
      const dRep = dicts.report_date;
      const dSf = dicts.flag_subflags;

      const cIss = cols.issuer;
      const cTen = cols.tenor_bucket;
      const cSrc = cols.pricing_source;
      const cAct = cols.action;
      const cEvt = cols.event_type;
      const cCap = cols.is_capped;
      const cSpr = cols.par_spread_bps;
      const cAsset = cols.asset_name;
      const cUpiU = cols.upi_underlier;
      const cUid = cols.underlier_id;
      const cUpi = cols.upi;
      const cRep = cols.report_date;
      const cDis = cols.dissem_id;
      const cExecTs = cols.exec_ts;
      const cEvTs = cols.event_ts;
      const cSf = cols.flag_subflags;
      const needRepDate = Boolean(noFlagDbf.reportedSince);
      const searchQ = noFlagDbf.searchQ;
      const actionFilter = noFlagDbf.actionFilter;
      const parsedSf = Array.isArray(dSf) ? dSf.map((s) => parseSubflagsStr(s)) : null;

      const issOk = new Uint8Array(dIss.length);
      for (let i = 0; i < dIss.length; i++) {
        const iss = dIss[i];
        const dbRow = state.dbRowByIssuer.get(iss);
        const tierKey = dbRow ? dbRow.tierKey : "na";
        issOk[i] = matchesDbIssuerFilters(iss, tierKey, noFlagDbf) ? 1 : 0;
      }

      for (let idx = 0; idx < count; idx++) {
        const iIdx = cIss[idx];
        if (!issOk[iIdx]) continue;
        const ten = dTen[cTen[idx]];
        const src = dSrc[cSrc[idx]];
        const spr = cSpr[idx];
        let repDate = "";
        if (needRepDate) {
          repDate = dRep[cRep[idx]];
          if (!repDate) {
            const tsFallback = cEvTs?.[idx] ?? cExecTs?.[idx];
            if (tsFallback !== null && tsFallback !== undefined && Number.isFinite(tsFallback)) {
              repDate = new Date(tsFallback * 1000).toISOString().slice(0, 10);
            }
          }
        }
        if (!matchesDbPrintFilter(ten, src, cCap[idx] === 1, spr, repDate, noFlagDbf)) continue;
        if (actionFilter === "newt" && dAct[cAct[idx]] !== "NEWT") continue;
        else if (actionFilter === "amended" && dAct[cAct[idx]] !== "CORR") continue;
        else if (actionFilter === "bilateral") {
          const a = dAct[cAct[idx]];
          if (!["MODI", "TERM", "EXER", "REVI"].includes(a)) continue;
        }
        if (searchQ) {
          const hit =
            dIss[iIdx].toLowerCase().includes(searchQ) ||
            dAsset[cAsset[idx]].toLowerCase().includes(searchQ) ||
            dUpiU[cUpiU[idx]].toLowerCase().includes(searchQ) ||
            dUid[cUid[idx]].toLowerCase().includes(searchQ) ||
            cDis[idx].toLowerCase().includes(searchQ) ||
            dUpi[cUpi[idx]].toLowerCase().includes(searchQ) ||
            dRep[cRep[idx]].toLowerCase().includes(searchQ);
          if (!hit) continue;
        }
        const sfs = parsedSf && cSf
          ? parsedSf[cSf[idx]]
          : inferFallbackSubflags(src, dAct[cAct[idx]], dEvt ? dEvt[cEvt[idx]] : "");
        recordPrint(src, cCap[idx] === 1, sfs);
      }
      return counts;
    }

    const searchQ = noFlagDbf.searchQ;
    const issOkCache = new Map();
    for (const r of state.rows || []) {
      if (searchQ && !r.issuer.toLowerCase().includes(searchQ)) continue;
      let okIss = issOkCache.get(r.issuer);
      if (okIss === undefined) {
        const dbRow = state.dbRowByIssuer.get(r.issuer);
        okIss = matchesDbIssuerFilters(r.issuer, dbRow ? dbRow.tierKey : "na", noFlagDbf);
        issOkCache.set(r.issuer, okIss);
      }
      if (!okIss) continue;
      if (!matchesDbPrintFilter(r.tenor, r.source, r.isCapped, r.spread, r.reportDate || r.date, noFlagDbf)) continue;
      recordPrint(r.source, r.isCapped, r.subflags);
    }
    return counts;
  }

  function getDbMultiItemLabel(key, val) {
    if (key === "groupings") return getGroupingLabel(val);
    if (key === "quality") return DB_QUALITY_OPTS.find((d) => d.key === val)?.label || val;
    if (key === "ufroFlags") {
      const def = DATA_FLAG_DEFS.find((d) => d.key === val);
      if (def) return def.label;
      return getSubflagLabel(val);
    }
    return val;
  }

  function renderDbMultiDropdown(key) {
    const meta = DB_MULTI_META[key];
    if (!meta) return;
    const selSet = state.dbMulti[key];
    const sumEl = el(meta.summary);
    const trigEl = el(meta.trigger);
    const listEl = el(meta.list);

    if (sumEl) {
      if (!selSet.size) {
        sumEl.textContent = meta.allLabel;
      } else if (key === "ufroFlags") {
        const effLabels = getDbFlagSelectionSummary(selSet);
        sumEl.textContent = effLabels.length <= 2 ? effLabels.join(", ") : `${effLabels.length} selected`;
      } else if (selSet.size <= 2) {
        sumEl.textContent = [...selSet].map((v) => getDbMultiItemLabel(key, v)).join(", ");
      } else {
        sumEl.textContent = `${selSet.size} selected`;
      }
    }
    if (trigEl) trigEl.classList.toggle("has-selection", selSet.size > 0);
    if (!listEl) return;

    const prevScroll = listEl.scrollTop;
    if (key === "groupings") {
      const renderOpt = (gKey, label, desc) => {
        const count = state.dbGroupingSets.get(gKey)?.size || 0;
        const checked = selSet.has(gKey) ? "checked" : "";
        return `<label class="groupings-option" title="${escapeHtml(desc || label)}">
          <span class="groupings-opt-main">
            <input type="checkbox" value="${escapeHtml(gKey)}" ${checked} />
            <span class="groupings-opt-label">${escapeHtml(label)}</span>
          </span>
          <span class="groupings-opt-count">${count.toLocaleString()}</span>
        </label>`;
      };
      const parts = [
        `<div class="groupings-category">Smart Groupings</div>`,
        ...SMART_GROUPING_DEFS.map((d) => renderOpt(d.key, d.label, d.desc)),
        `<div class="groupings-category">Quality</div>`,
        ...QUALITY_GROUPING_DEFS.map((d) => renderOpt(d.key, d.label, d.desc)),
        `<div class="groupings-category">Theme</div>`,
        ...[...THEME_DEFS, THEME_DEFAULT].map((d) => {
          const gKey = `theme:${d.key}`;
          const count = state.dbGroupingSets.get(gKey)?.size || 0;
          const checked = selSet.has(gKey) ? "checked" : "";
          return `<label class="groupings-option" title="${escapeHtml(`${d.label} (${Math.round(d.recovery * 100)}% recovery)`)}">
            <span class="groupings-opt-main">
              <input type="checkbox" value="${escapeHtml(gKey)}" ${checked} />
              <span class="groupings-theme-icon ${d.cls}">${themeIconSvg(d.key)}</span>
              <span class="groupings-opt-label">${escapeHtml(d.label)}</span>
            </span>
            <span class="groupings-opt-count">${count.toLocaleString()}</span>
          </label>`;
        }),
      ];
      listEl.innerHTML = parts.join("");
    } else if (key === "quality") {
      listEl.innerHTML = DB_QUALITY_OPTS.map(
        (d) => `<label class="groupings-option">
          <span class="groupings-opt-main">
            <input type="checkbox" value="${escapeHtml(d.key)}" ${selSet.has(d.key) ? "checked" : ""} />
            <span class="groupings-opt-label">${escapeHtml(d.label)}</span>
          </span>
        </label>`
      ).join("");
    } else if (key === "tenor") {
      listEl.innerHTML = DB_TENOR_OPTS.map(
        (t) => `<label class="groupings-option">
          <span class="groupings-opt-main">
            <input type="checkbox" value="${escapeHtml(t)}" ${selSet.has(t) ? "checked" : ""} />
            <span class="groupings-opt-label">${escapeHtml(t)}</span>
          </span>
        </label>`
      ).join("");
    } else if (key === "source") {
      listEl.innerHTML = DB_SOURCE_OPTS.map(
        (s) => `<label class="groupings-option">
          <span class="groupings-opt-main">
            <input type="checkbox" value="${escapeHtml(s)}" ${selSet.has(s) ? "checked" : ""} />
            <span class="groupings-opt-label">${escapeHtml(s)}</span>
          </span>
        </label>`
      ).join("");
    } else if (key === "ufroFlags") {
      const tree = getDynamicDataFlagTree();
      const flagCounts = computeDbFlagCounts(getDbFilters());
      const parts = [];
      for (const d of tree) {
        const children = d.children || [];
        const parentCount = flagCounts[d.key] || 0;
        const childCountsSum = children.reduce((acc, ch) => acc + (flagCounts.sub.get(ch.key) || 0), 0);
        const isMultiOverlap = children.length > 0 && childCountsSum > parentCount;
        const parentChecked =
          selSet.has(d.key) || (children.length > 0 && children.every((c) => selSet.has(c.key)));
        const countTip = isMultiOverlap
          ? `${parentCount.toLocaleString()} unique prints (sub-flags sum to ${childCountsSum.toLocaleString()} because prints can match multiple sub-flags)`
          : `${parentCount.toLocaleString()} prints`;
        if (children.length) {
          const isExpanded = state.dbExpandedFlagParents.has(d.key);
          parts.push(`<div class="groupings-option groupings-parent-row" data-flag-parent="${escapeHtml(d.key)}">
            <label class="groupings-opt-main groupings-parent-label">
              <input type="checkbox" value="${escapeHtml(d.key)}" data-flag-role="parent" ${parentChecked ? "checked" : ""} />
              <span class="db-ufro-dot ${d.dotCls}" aria-hidden="true"></span>
              <span class="groupings-opt-label">${escapeHtml(d.label)}</span>
            </label>
            <span class="groupings-opt-right">
              <span class="groupings-opt-count" title="${escapeHtml(countTip)}">(${parentCount.toLocaleString()})</span>
              <button type="button" class="flag-accordion-btn${isExpanded ? " is-open" : ""}" data-flag-expand="${escapeHtml(d.key)}" aria-expanded="${isExpanded}" title="${isExpanded ? "Hide" : "Show"} ${children.length} sub-flags" aria-label="Toggle ${escapeHtml(d.label)} sub-flags">
                <span class="flag-accordion-caret" aria-hidden="true">${isExpanded ? "▾" : "▸"}</span>
              </button>
            </span>
          </div>`);
          const childRows = [];
          for (const ch of children) {
            const chCount = flagCounts.sub.get(ch.key) || 0;
            const chChecked = selSet.has(d.key) || selSet.has(ch.key);
            childRows.push(`<label class="groupings-option is-subflag" data-parent-flag="${escapeHtml(d.key)}">
              <span class="groupings-opt-main">
                <input type="checkbox" value="${escapeHtml(ch.key)}" data-flag-role="child" data-parent-key="${escapeHtml(d.key)}" ${chChecked ? "checked" : ""} />
                <span class="groupings-opt-label">${escapeHtml(ch.label)}</span>
              </span>
              <span class="groupings-opt-count">(${chCount.toLocaleString()})</span>
            </label>`);
          }
          parts.push(`<div class="flag-subflags-panel${isExpanded ? "" : " hidden"}" data-flag-panel="${escapeHtml(d.key)}">${childRows.join("")}</div>`);
        } else {
          parts.push(`<label class="groupings-option" data-flag-parent="${escapeHtml(d.key)}">
            <span class="groupings-opt-main">
              <input type="checkbox" value="${escapeHtml(d.key)}" data-flag-role="leaf" ${parentChecked ? "checked" : ""} />
              <span class="db-ufro-dot ${d.dotCls}" aria-hidden="true"></span>
              <span class="groupings-opt-label">${escapeHtml(d.label)}</span>
            </span>
            <span class="groupings-opt-count" title="${escapeHtml(countTip)}">(${parentCount.toLocaleString()})</span>
          </label>`);
        }
      }
      listEl.innerHTML = parts.join("");
      for (const d of tree) {
        const children = d.children || [];
        if (!children.length) continue;
        const parentCb = listEl.querySelector(`input[data-flag-role="parent"][value="${d.key}"]`);
        if (!parentCb) continue;
        const selKids = children.filter((c) => selSet.has(c.key)).length;
        const allKids = selSet.has(d.key) || selKids === children.length;
        parentCb.checked = allKids;
        parentCb.indeterminate = !allKids && selKids > 0;
      }
    }
    listEl.scrollTop = prevScroll;
  }

  function renderAllDbMultiDropdowns() {
    for (const key of Object.keys(DB_MULTI_META)) {
      renderDbMultiDropdown(key);
    }
  }

  function syncReportedSinceUi() {
    const input = el("dbReportedSince");
    const clearBtn = el("dbReportedSinceClear");
    const hasVal = Boolean((input?.value || "").trim());
    input?.classList.toggle("has-selection", hasVal);
    clearBtn?.classList.toggle("hidden", !hasVal);
  }

  function syncMinPrintsWindowUi() {
    const sel = el("dbMinPrintsWindow");
    if (!sel) return;
    sel.classList.toggle("has-selection", Boolean(sel.value));
  }

  function getDbFilters() {
    const maxRaw = (el("dbMaxSpread")?.value || "").trim();
    const maxParsed = maxRaw !== "" ? Number(maxRaw) : 0;
    const sinceRaw = (el("dbReportedSince")?.value || "").trim();
    const reportedSince = /^\d{4}-\d{2}-\d{2}$/.test(sinceRaw) ? sinceRaw : "";
    return {
      searchQ: (el("dbSearch")?.value || "").trim().toLowerCase(),
      groupings: state.dbMulti.groupings,
      qualities: state.dbMulti.quality,
      tenors: state.dbMulti.tenor,
      sources: state.dbMulti.source,
      ufroFlags: state.dbMulti.ufroFlags,
      maxSpread: Number.isFinite(maxParsed) && maxParsed > 0 ? maxParsed : 0,
      reportedSince,
      actionFilter: el("dbRawAction")?.value || "all",
      minPrints: Math.max(1, Number(el("dbMinPrints")?.value) || 1),
      minPrintsWindow: el("dbMinPrintsWindow")?.value || "",
    };
  }

  function matchesDbPrintFilter(tenor, source, isCapped, spread, reportDate, dbf, subflags = []) {
    if (dbf.reportedSince && (!reportDate || reportDate < dbf.reportedSince)) return false;
    if (dbf.tenors.size && !dbf.tenors.has(tenor)) return false;
    if (dbf.sources.size && !dbf.sources.has(source)) return false;
    if (dbf.maxSpread > 0 && (spread === null || spread === undefined || !Number.isFinite(spread) || spread < 0.5 || spread > dbf.maxSpread)) return false;
    if (dbf.ufroFlags.size) {
      const isUnp = isLifecycleUnpriced(source);
      const isAmb = source === "ufro_ambiguous";
      const isCapU = isFlaggedCappedUfro(source, isCapped);
      const isBilat = isBilateralAction(source);
      const isChum = isChumBucket(source);
      const isClean = !isUnp && !isAmb && !isCapU && !isBilat && !isChum;
      let ok =
        (dbf.ufroFlags.has("clean") && isClean) ||
        (dbf.ufroFlags.has("unpriced") && isUnp) ||
        (dbf.ufroFlags.has("ambig") && isAmb) ||
        (dbf.ufroFlags.has("capped") && isCapU) ||
        (dbf.ufroFlags.has("bilateral") && isBilat) ||
        (dbf.ufroFlags.has("chum") && isChum);
      if (!ok && Array.isArray(subflags) && subflags.length) {
        for (const sf of subflags) {
          if (dbf.ufroFlags.has(sf)) {
            ok = true;
            break;
          }
        }
      }
      if (!ok) return false;
    }
    return true;
  }

  function matchesDbIssuerFilters(issuer, tierKey, dbf) {
    if (dbf.groupings.size) {
      let hit = false;
      for (const gk of dbf.groupings) {
        if (state.dbGroupingSets.get(gk)?.has(issuer)) {
          hit = true;
          break;
        }
      }
      if (!hit) return false;
    }
    if (dbf.qualities.size && !dbf.qualities.has(tierKey)) return false;
    return true;
  }

  function computeRawFlagCounts(allRows = state.rows) {
    const rawFlagsByIssuer = new Map();
    for (const r of allRows) {
      const isUnp = isLifecycleUnpriced(r.source);
      const isAmb = r.source === "ufro_ambiguous";
      const isCapU = isFlaggedCappedUfro(r.source, r.isCapped);
      const isBilat = isBilateralAction(r.source);
      const isChum = isChumBucket(r.source);
      if (!isUnp && !isAmb && !isCapU && !isBilat && !isChum) continue;
      let rf = rawFlagsByIssuer.get(r.issuer);
      if (!rf) {
        rf = { rawUnpriced: 0, rawAmbig: 0, rawCapU: 0, rawBilat: 0, rawChum: 0 };
        rawFlagsByIssuer.set(r.issuer, rf);
      }
      if (isUnp) rf.rawUnpriced += 1;
      if (isAmb) rf.rawAmbig += 1;
      if (isCapU) rf.rawCapU += 1;
      if (isBilat) rf.rawBilat += 1;
      if (isChum) rf.rawChum += 1;
    }
    return rawFlagsByIssuer;
  }

  function aggregateIssuerRows(sourceRows, rawFlagLookup = null) {
    const rawFlagsByIssuer = rawFlagLookup || computeRawFlagCounts(state.rows);
    const byIssuer = new Map();
    const availTenorSet = new Set();

    for (const r of sourceRows) {
      if (TENOR_ORDER.includes(r.tenor)) availTenorSet.add(r.tenor);
      let acc = byIssuer.get(r.issuer);
      if (!acc) {
        acc = {
          byTenorDate: new Map(),
          byTenorLastTs: new Map(),
          byTenorLastPuf: new Map(),
          byTenorLastEffRec: new Map(),
          byDateCount: new Map(),
          byTenorDateCount: new Map(),
          lastTs: -Infinity,
          lastSpread: null,
          lastTenor: null,
          lastEffRec: null,
          count: 0,
          volumeM: 0,
          hasCapped: false,
          unpricedCount: 0,
          ambigUfroCount: 0,
          cappedUfroCount: 0,
          bilateralCount: 0,
          chumCount: 0,
          subflagCounts: new Map(),
          srcCounts: new Map(),
        };
        byIssuer.set(r.issuer, acc);
      }
      acc.count += 1;
      const dKey = r.date || r.reportDate || "";
      if (dKey) {
        acc.byDateCount.set(dKey, (acc.byDateCount.get(dKey) || 0) + 1);
        if (TENOR_ORDER.includes(r.tenor)) {
          let td = acc.byTenorDateCount.get(r.tenor);
          if (!td) {
            td = new Map();
            acc.byTenorDateCount.set(r.tenor, td);
          }
          td.set(dKey, (td.get(dKey) || 0) + 1);
        }
      }
      if (r.notionalM && r.notionalM > 0) acc.volumeM += r.notionalM;
      if (r.isCapped) acc.hasCapped = true;
      if (isLifecycleUnpriced(r.source)) acc.unpricedCount += 1;
      if (r.source === "ufro_ambiguous") acc.ambigUfroCount += 1;
      if (isFlaggedCappedUfro(r.source, r.isCapped)) acc.cappedUfroCount += 1;
      if (isBilateralAction(r.source)) acc.bilateralCount += 1;
      if (isChumBucket(r.source)) acc.chumCount += 1;
      if (Array.isArray(r.subflags) && r.subflags.length) {
        for (const sf of r.subflags) {
          acc.subflagCounts.set(sf, (acc.subflagCounts.get(sf) || 0) + 1);
        }
      }
      acc.srcCounts.set(r.source, (acc.srcCounts.get(r.source) || 0) + 1);
      if (r.ts >= acc.lastTs) {
        acc.lastTs = r.ts;
      }

      if (isSpreadChartable(r.source, r.spread)) {
        if (acc.lastSpreadTs === undefined || r.ts >= acc.lastSpreadTs) {
          acc.lastSpreadTs = r.ts;
          acc.lastSpread = r.spread;
          acc.lastTenor = r.tenor;
          acc.lastEffRec = r.effRec !== null && r.effRec !== undefined && Number.isFinite(r.effRec) ? r.effRec : null;
        }
        if (TENOR_ORDER.includes(r.tenor)) {
          if (!acc.byTenorDate.has(r.tenor)) acc.byTenorDate.set(r.tenor, new Map());
          const dm = acc.byTenorDate.get(r.tenor);
          if (!dm.has(r.date)) dm.set(r.date, []);
          dm.get(r.date).push(r.spread);
          if (r.ts >= (acc.byTenorLastTs.get(r.tenor) ?? -Infinity)) {
            acc.byTenorLastTs.set(r.tenor, r.ts);
            if (r.puf !== null && r.puf !== undefined && Number.isFinite(r.puf)) {
              acc.byTenorLastPuf.set(r.tenor, r.puf);
            }
            if (r.effRec !== null && r.effRec !== undefined && Number.isFinite(r.effRec)) {
              acc.byTenorLastEffRec.set(r.tenor, r.effRec);
            }
          }
        }
      }
    }

    const availTenors = TENOR_ORDER.filter((t) => availTenorSet.has(t));
    const rows = [];

    for (const [issuer, acc] of byIssuer.entries()) {
      const themeInfo = classifyIssuerTheme(issuer);
      const rf = rawFlagsByIssuer.get(issuer);
      const unpricedCount = acc.unpricedCount;
      const ambigUfroCount = acc.ambigUfroCount;
      const cappedUfroCount = acc.cappedUfroCount;
      const bilateralCount = acc.bilateralCount;
      const chumCount = acc.chumCount;
      const hasUnpriced = unpricedCount > 0;
      const hasAmbigUfro = ambigUfroCount > 0;
      const hasCappedUfro = cappedUfroCount > 0;
      const hasBilateral = bilateralCount > 0;
      const hasChum = chumCount > 0;
      const row = {
        issuer,
        group: badgeText(issuer),
        ...themeInfo,
        chg5y: null,
        volumeM: Number(acc.volumeM.toFixed(2)),
        hasCapped: acc.hasCapped,
        unpricedCount,
        ambigUfroCount,
        cappedUfroCount,
        bilateralCount,
        chumCount,
        subflagCounts: acc.subflagCounts,
        rawUnpricedCount: rf ? rf.rawUnpriced : 0,
        rawAmbigUfroCount: rf ? rf.rawAmbig : 0,
        rawCappedUfroCount: rf ? rf.rawCapU : 0,
        rawBilateralCount: rf ? rf.rawBilat : 0,
        rawChumCount: rf ? rf.rawChum : 0,
        hasUnpriced,
        hasAmbigUfro,
        hasCappedUfro,
        hasBilateral,
        hasChum,
        ufroFlagRank: computeFlagRank(hasAmbigUfro, hasCappedUfro, hasBilateral, hasChum, hasUnpriced),
        total_prints: acc.count,
        primary_source: "",
        last_trade_ts: acc.lastTs,
        last_trade: fmtLocalDateTime(acc.lastTs, { withYear: true }),
      };

      let bestSrc = "";
      let bestSrcCnt = -1;
      for (const [sName, cnt] of acc.srcCounts.entries()) {
        if (cnt > bestSrcCnt) {
          bestSrcCnt = cnt;
          bestSrc = sName;
        }
      }
      row.primary_source = sourceLabel(bestSrc);

      const printDates = [...acc.byDateCount.keys()].sort();
      row._printDays = {
        dates: printDates,
        counts: printDates.map((d) => acc.byDateCount.get(d)),
      };
      row._tenorPrintDays = {};
      for (const [t, td] of acc.byTenorDateCount.entries()) {
        const tDates = [...td.keys()].sort();
        row._tenorPrintDays[t] = {
          dates: tDates,
          counts: tDates.map((d) => td.get(d)),
        };
      }

      row._tenorSeries = {};
      for (const t of availTenors) {
        const dm = acc.byTenorDate.get(t);
        if (!dm || dm.size === 0) {
          row[t] = null;
          row[`pd_${t}`] = null;
          row[`last_trade_${t}`] = null;
          continue;
        }
        const sortedDays = [...dm.keys()].sort();
        const dailyMedians = sortedDays.map((d) => median(dm.get(d)));
        row._tenorSeries[t] = { dates: sortedDays, medians: dailyMedians };
        const latestMed = dailyMedians[dailyMedians.length - 1];
        const effRecT = acc.byTenorLastEffRec.has(t) ? acc.byTenorLastEffRec.get(t) : null;
        const pufT = acc.byTenorLastPuf.has(t) ? acc.byTenorLastPuf.get(t) : null;
        row[t] = Number.isFinite(latestMed) ? Number(latestMed.toFixed(1)) : null;
        row[`eff_rec_${t}`] = effRecT;
        row[`puf_${t}`] = pufT;
        row[`pd_${t}`] = computeImpliedDefaultPct(row[t], t, themeInfo.recovery, effRecT);
        row[`last_trade_${t}`] = acc.byTenorLastTs.has(t) ? fmtLocalDateTime(acc.byTenorLastTs.get(t), { withYear: true }) : null;
        if (t === "5Y" && dailyMedians.length >= 2) {
          const prevMed = dailyMedians[dailyMedians.length - 2];
          if (Number.isFinite(latestMed) && Number.isFinite(prevMed)) {
            row.chg5y = Number((latestMed - prevMed).toFixed(1));
          }
        }
      }

      const refSpread = row["5Y"] !== undefined && row["5Y"] !== null ? row["5Y"] : acc.lastSpread;
      Object.assign(row, classifyTier(refSpread));
      const cdsTenor =
        row["5Y"] !== undefined && row["5Y"] !== null
          ? "5Y"
          : TENOR_ORDER.includes(acc.lastTenor)
          ? acc.lastTenor
          : availTenors.find((t) => row[t] !== null && row[t] !== undefined) || "5Y";
      const cdsSpread =
        row[cdsTenor] !== undefined && row[cdsTenor] !== null
          ? row[cdsTenor]
          : acc.lastSpread !== null
          ? Number(acc.lastSpread.toFixed(1))
          : null;
      row.cds_tenor = cdsTenor;
      row.cds_spread = cdsSpread;
      const cdsEffRec = row[`eff_rec_${cdsTenor}`] ?? acc.lastEffRec ?? null;
      row.cds_pd = computeImpliedDefaultPct(cdsSpread, cdsTenor, themeInfo.recovery, cdsEffRec);
      rows.push(row);
    }

    return { rows, rowByIssuer: new Map(rows.map((r) => [r.issuer, r])), availTenors };
  }

  function buildDatabaseRows(dbf = getDbFilters()) {
    const dbPrintRows = state.rows.filter((r) =>
      matchesDbPrintFilter(r.tenor, r.source, r.isCapped, r.spread, r.reportDate || r.date, dbf, r.subflags)
    );
    const agg = aggregateIssuerRows(dbPrintRows);
    state.dbAllRows = agg.rows;
    state.dbRowByIssuer = agg.rowByIssuer;
    state.dbTenors = agg.availTenors;
    if (state.dbSort.col === "5Y" && !agg.availTenors.includes("5Y") && agg.availTenors.length) {
      state.dbSort.col = agg.availTenors[0];
    }
  }

  const RAW_COLS_KEY = "dtcc_raw_cols_v1";
  const RAW_PRINT_COLS = [
    { key: "exec_ts", label: "Execution Timestamp", kind: "ts" },
    { key: "event_ts", label: "Event Timestamp", kind: "ts" },
    { key: "report_date", label: "Report Date", kind: "dict", derived: true },
    { key: "issuer", label: "Issuer", kind: "dict", cls: "raw-sticky-col", derived: true },
    { key: "ufro_flags", label: "Data Flags", kind: "flags", cls: "ufro-flags-col", derived: true, title: DATA_FLAGS_HEADER_TITLE },
    { key: "flag_subflags", label: "Data Sub-Flags", kind: "subflags", derived: true, title: "Granular sub-flag reason(s) explaining why a Data Flag was applied" },
    { key: "par_spread_bps", label: "Solved Spread (bps)", kind: "num", num: true, dec: 2, derived: true },
    { key: "clean_puf_pct", label: "Clean PUF (%)", kind: "num", num: true, dec: 2, derived: true, title: "Clean Points Upfront (%) used by the solver (signed; negative = tight of coupon)" },
    { key: "effective_recovery", label: "Solver Rec", kind: "num", num: true, dec: 2, derived: true, title: "Effective quoting recovery used by solve_par_spread_vec" },
    { key: "effective_coupon_bps", label: "Solver Coupon (bps)", kind: "num", num: true, dec: 1, derived: true, title: "Coupon used by solver (matches native coupon or ISDA/convention-inferred coupon when blank)" },
    { key: "pricing_source", label: "Pricing Source", kind: "src", derived: true },
    { key: "exact_5m_fingerprint", label: "Exact 5M Fingerprint", kind: "bool", derived: true },
    { key: "capped_notional_basis", label: "Capped Basis", kind: "dict", derived: true },
    { key: "tenor_bucket", label: "Tenor", kind: "dict", derived: true },
    { key: "tenor_yrs", label: "Tenor (Yrs)", kind: "num", num: true, dec: 2, derived: true },
    { key: "action", label: "Action Type", kind: "dict" },
    { key: "event_type", label: "Event Type", kind: "dict" },
    { key: "coupon_bps", label: "Fixed Rate / Coupon (bps)", kind: "num", num: true, dec: 1 },
    { key: "notional_raw", label: "Notional Amount (Raw)", kind: "dict", num: true },
    { key: "notional_ccy", label: "Notional Ccy", kind: "dict" },
    { key: "notional_usd_m", label: "Notional USD ($M)", kind: "num", num: true, dec: 3, derived: true },
    { key: "other_pmt", label: "Other Payment Amt", kind: "num", num: true, dec: 2 },
    { key: "other_pmt_type", label: "Other Pmt Type", kind: "dict" },
    { key: "other_pmt_ccy", label: "Other Pmt Ccy", kind: "dict" },
    { key: "spread_raw", label: "Spread-Leg 1 (Raw)", kind: "num", num: true, dec: 6 },
    { key: "spread_unit", label: "Spread Notation", kind: "dict" },
    { key: "price", label: "Price (Raw)", kind: "num", num: true, dec: 4 },
    { key: "price_unit", label: "Price Notation", kind: "dict" },
    { key: "exp_dt", label: "Expiration Date", kind: "dict" },
    { key: "asset_name", label: "Underlying Asset Name", kind: "dict" },
    { key: "upi_underlier", label: "UPI Underlier Name", kind: "dict" },
    { key: "underlier_id", label: "Underlier ID-Leg 1", kind: "dict" },
    { key: "ref_entity", label: "UPI Reference Entity", kind: "dict" },
    { key: "product_name", label: "Product Name", kind: "dict" },
    { key: "is_sub", label: "Subordinated", kind: "bool", derived: true },
    { key: "upi", label: "UPI", kind: "dict" },
    { key: "dissem_id", label: "Dissemination ID", kind: "str" },
    { key: "orig_id", label: "Original Dissemination ID", kind: "str" },
  ];
  const RAW_DEFAULT_COL_KEYS = RAW_PRINT_COLS.map((c) => c.key);

  function loadRawVisibleCols() {
    try {
      const saved = JSON.parse(localStorage.getItem(RAW_COLS_KEY) || "null");
      if (Array.isArray(saved) && saved.length) {
        return new Set(saved.map(String));
      }
    } catch (_) {
      // Ignore parse errors
    }
    return new Set(RAW_DEFAULT_COL_KEYS);
  }

  function saveRawVisibleCols() {
    try {
      localStorage.setItem(RAW_COLS_KEY, JSON.stringify([...(state.rawVisibleCols || RAW_DEFAULT_COL_KEYS)]));
    } catch (_) {
      // Ignore quota errors
    }
  }

  function getAllRawColSpecs() {
    const extras = (state.rawPrints?.extraCols || []).map((c) => ({
      key: c.key,
      label: c.label,
      kind: "dict",
      extraNative: true,
    }));
    return [...RAW_PRINT_COLS, ...extras];
  }

  function getActiveRawColSpecs() {
    if (!state.rawVisibleCols) state.rawVisibleCols = loadRawVisibleCols();
    const allSpecs = getAllRawColSpecs();
    const visible = allSpecs.filter((c) => state.rawVisibleCols.has(c.key));
    return visible.length ? visible : [RAW_PRINT_COLS[0], RAW_PRINT_COLS[3]];
  }

  function setRawColsOpen(open) {
    state.rawColsOpen = Boolean(open);
    const menuEl = el("dbRawColsMenu");
    const btnEl = el("dbRawColsBtn");
    menuEl?.classList.toggle("hidden", !state.rawColsOpen);
    btnEl?.setAttribute("aria-expanded", String(state.rawColsOpen));
    if (state.rawColsOpen) {
      renderRawColsMenu();
      clampColsMenuToViewport(menuEl, btnEl);
    }
  }

  function renderRawColsMenu() {
    const listEl = el("dbRawColsList");
    const btnEl = el("dbRawColsBtn");
    if (!state.rawVisibleCols) state.rawVisibleCols = loadRawVisibleCols();
    const allSpecs = getAllRawColSpecs();
    const activeCount = allSpecs.filter((c) => state.rawVisibleCols.has(c.key)).length;
    if (btnEl) {
      btnEl.textContent = `Columns (${activeCount}/${allSpecs.length}) ▾`;
    }
    if (!listEl) return;

    const prevScroll = listEl.scrollTop;
    const derived = allSpecs.filter((c) => c.derived);
    const coreNative = allSpecs.filter((c) => !c.derived && !c.extraNative);
    const extraNative = allSpecs.filter((c) => c.extraNative);

    const renderGroup = (title, items) => {
      if (!items.length) return "";
      const rows = items
        .map(
          (c) => `<label class="groupings-option">
            <span class="groupings-opt-main">
              <input type="checkbox" value="${escapeHtml(c.key)}" ${state.rawVisibleCols.has(c.key) ? "checked" : ""} />
              <span class="groupings-opt-label">${escapeHtml(c.label)}</span>
            </span>
          </label>`
        )
        .join("");
      return `<div class="groupings-category">${escapeHtml(title)}</div>${rows}`;
    };

    listEl.innerHTML =
      renderGroup(`Tool-Derived (${derived.length})`, derived) +
      renderGroup(`Core Native DTCC (${coreNative.length})`, coreNative) +
      renderGroup(`Extra Native DTCC (${extraNative.length})`, extraNative);
    listEl.scrollTop = prevScroll;
  }

  const RAW_EXACT_SOURCES = new Set(["direct_bps", "direct_spread", "clean_price", "ufro_signed", "ufro_capped_verified"]);
  const RAW_FLAG_SVG = `<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path class="ufro-flag-pole" d="M3.25 1.75v12.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/><path class="ufro-flag-cloth" d="M3.5 2.5h8.25l-1.9 3 1.9 3H3.5z" stroke-linejoin="round"/></svg>`;
  const RAW_COPY_SVG = `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5.5" y="5.5" width="8" height="8" rx="1.4"/><path d="M10.5 5.5V3.9A1.4 1.4 0 0 0 9.1 2.5H3.9A1.4 1.4 0 0 0 2.5 3.9v5.2a1.4 1.4 0 0 0 1.4 1.4h1.6"/></svg>`;
  const RAW_CHECK_SVG = `<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3.2 8.4 6.6 11.8 12.8 4.4"/></svg>`;

  function buildRawPrintJson(idx) {
    if (!state.rawPrints) return "{}";
    const { dicts, cols } = state.rawPrints;
    const src = dicts.pricing_source[cols.pricing_source[idx]] || "";
    const act = dicts.action?.[cols.action?.[idx]] || "";
    const evt = dicts.event_type?.[cols.event_type?.[idx]] || "";
    const sfRaw = dicts.flag_subflags && cols.flag_subflags ? dicts.flag_subflags[cols.flag_subflags[idx]] : "";
    const sfKeys = sfRaw ? parseSubflagsStr(sfRaw) : inferFallbackSubflags(src, act, evt);
    const isUnp = isLifecycleUnpriced(src);
    const isAmb = src === "ufro_ambiguous";
    const isCapU = isFlaggedCappedUfro(src, cols.is_capped[idx] === 1);
    const isBilat = isBilateralAction(src);
    const isChum = isChumBucket(src);

    const readVal = (c) => {
      if (c.key === "exec_ts" || c.key === "event_ts") {
        const v = cols[c.key]?.[idx];
        return v !== null && v !== undefined && Number.isFinite(v)
          ? new Date(v * 1000).toISOString().replace(".000Z", "Z")
          : null;
      }
      if (c.key === "ufro_flags") {
        return {
          unpriced_print: isUnp,
          ambiguous_ufro: isAmb,
          capped_ufro: isCapU,
          bilateral_action: isBilat,
          chum_bucket: isChum,
        };
      }
      if (c.key === "flag_subflags") {
        return sfKeys.length ? sfKeys.map((k) => getSubflagLabel(k)) : null;
      }
      if (c.key === "is_sub" || c.key === "exact_5m_fingerprint") {
        return Boolean(cols[c.key]?.[idx]);
      }
      if (c.kind === "num") {
        const v = cols[c.key]?.[idx];
        return v !== null && v !== undefined && Number.isFinite(v) ? v : null;
      }
      if (c.kind === "str") {
        const v = cols[c.key]?.[idx];
        return v ? String(v) : null;
      }
      const v = dicts[c.key] && cols[c.key] ? dicts[c.key][cols[c.key][idx]] : "";
      return v ? String(v) : null;
    };

    const TOP_LEAD_KEYS = new Set(["exec_ts", "event_ts", "report_date", "issuer"]);
    const allSpecs = getAllRawColSpecs();
    const setUnique = (target, c) => {
      const k = Object.prototype.hasOwnProperty.call(target, c.label) ? c.key : c.label;
      target[k] = readVal(c);
    };

    const obj = {};
    for (const c of allSpecs) {
      if (TOP_LEAD_KEYS.has(c.key)) setUnique(obj, c);
    }

    const derivedObj = {};
    for (const c of allSpecs) {
      if (c.derived && !TOP_LEAD_KEYS.has(c.key)) setUnique(derivedObj, c);
    }
    derivedObj["Is Capped Notional"] = cols.is_capped?.[idx] === 1;
    obj["Tool Derived Attributes"] = derivedObj;

    for (const c of allSpecs) {
      if (!c.derived && !TOP_LEAD_KEYS.has(c.key)) setUnique(obj, c);
    }

    return JSON.stringify(obj, null, 2);
  }

  function copyTextToClipboard(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      return navigator.clipboard.writeText(text).catch(() => fallbackCopyText(text));
    }
    return fallbackCopyText(text);
  }

  function fallbackCopyText(text) {
    return new Promise((resolve, reject) => {
      try {
        const ta = document.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "");
        ta.style.position = "fixed";
        ta.style.left = "-9999px";
        ta.style.top = "0";
        document.body.appendChild(ta);
        ta.select();
        const ok = document.execCommand("copy");
        document.body.removeChild(ta);
        if (ok) resolve();
        else reject(new Error("execCommand copy failed"));
      } catch (err) {
        reject(err);
      }
    });
  }

  function buildFallbackRawPrints() {
    const srcRows = state.rows || [];
    const n = srcRows.length;
    const dicts = {
      issuer: [],
      report_date: [""],
      action: [""],
      event_type: [""],
      tenor_bucket: [],
      pricing_source: [],
      flag_subflags: [""],
      capped_notional_basis: [""],
      notional_raw: [],
      notional_ccy: [""],
      other_pmt_type: [""],
      other_pmt_ccy: [""],
      spread_unit: [""],
      price_unit: [""],
      exp_dt: [""],
      asset_name: [""],
      upi_underlier: [""],
      underlier_id: [""],
      ref_entity: [""],
      product_name: [""],
      upi: [""],
    };
    const mkMap = (arr) => {
      const m = new Map();
      arr.forEach((v, i) => m.set(v, i));
      return m;
    };
    const intern = (arr, map, val) => {
      const s = val == null ? "" : String(val);
      let idx = map.get(s);
      if (idx === undefined) {
        idx = arr.length;
        arr.push(s);
        map.set(s, idx);
      }
      return idx;
    };
    const issMap = mkMap(dicts.issuer);
    const repMap = mkMap(dicts.report_date);
    const tenMap = mkMap(dicts.tenor_bucket);
    const srcMap = mkMap(dicts.pricing_source);
    const sfMap = mkMap(dicts.flag_subflags);
    const notMap = mkMap(dicts.notional_raw);

    const zeros = () => new Array(n).fill(0);
    const nulls = () => new Array(n).fill(null);
    const empties = () => new Array(n).fill("");

    const cols = {
      issuer: new Array(n),
      report_date: zeros(),
      action: zeros(),
      event_type: zeros(),
      tenor_bucket: new Array(n),
      pricing_source: new Array(n),
      flag_subflags: zeros(),
      capped_notional_basis: zeros(),
      notional_raw: new Array(n),
      notional_ccy: zeros(),
      notional_usd_m: nulls(),
      other_pmt_type: zeros(),
      other_pmt_ccy: zeros(),
      spread_unit: zeros(),
      price_unit: zeros(),
      exp_dt: zeros(),
      asset_name: zeros(),
      upi_underlier: zeros(),
      underlier_id: zeros(),
      ref_entity: zeros(),
      product_name: zeros(),
      upi: zeros(),
      exec_ts: new Array(n),
      event_ts: nulls(),
      par_spread_bps: new Array(n),
      clean_puf_pct: nulls(),
      effective_recovery: nulls(),
      effective_coupon_bps: nulls(),
      tenor_yrs: nulls(),
      coupon_bps: new Array(n),
      other_pmt: nulls(),
      spread_raw: nulls(),
      price: nulls(),
      is_capped: new Array(n),
      exact_5m_fingerprint: zeros(),
      is_sub: zeros(),
      coupon_inferred: zeros(),
      dissem_id: empties(),
      orig_id: empties(),
    };

    const sortedRows = [...srcRows].sort((a, b) => (b.ts || 0) - (a.ts || 0));
    for (let i = 0; i < n; i++) {
      const r = sortedRows[i];
      cols.issuer[i] = intern(dicts.issuer, issMap, r.issuer);
      cols.report_date[i] = intern(dicts.report_date, repMap, r.reportDate || r.date || "");
      cols.tenor_bucket[i] = intern(dicts.tenor_bucket, tenMap, r.tenor);
      cols.pricing_source[i] = intern(dicts.pricing_source, srcMap, r.source);
      cols.flag_subflags[i] = intern(dicts.flag_subflags, sfMap, r.subflagsStr || "");
      const notStr = r.notionalM && r.notionalM > 0 ? `$${r.notionalM.toFixed(2)}M${r.isCapped ? "+" : ""}` : "";
      cols.notional_raw[i] = intern(dicts.notional_raw, notMap, notStr);
      cols.exec_ts[i] = r.ts;
      cols.par_spread_bps[i] = r.spread;
      cols.clean_puf_pct[i] = r.puf ?? null;
      cols.effective_recovery[i] = r.effRec ?? null;
      cols.effective_coupon_bps[i] = r.effCoupon ?? null;
      cols.notional_usd_m[i] = r.notionalM && r.notionalM > 0 ? r.notionalM : null;
      cols.coupon_bps[i] = r.coupon;
      cols.is_capped[i] = r.isCapped ? 1 : 0;
    }
    return { dicts, cols, count: n, extraCols: [], isFallback: true };
  }

  function ensureRawPrintsLoaded() {
    if (state.rawPrints) return Promise.resolve(state.rawPrints);
    if (state.rawPrintsPromise) return state.rawPrintsPromise;

    state.rawPrintsLoading = true;
    const notice = el("dbRawNotice");
    if (notice && state.dbMode === "raw") {
      notice.textContent = "Loading full cumulative DTCC raw prints dataset…";
      notice.className = "db-raw-notice is-info";
    }

    state.rawPrintsPromise = fetch(`data/raw_prints.json?t=${Date.now()}`, { cache: "no-store" })
      .then((resp) => {
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        return resp.json();
      })
      .then((json) => {
        const count = json?.cols?.exec_ts?.length || 0;
        if (!count || !json.dicts || !json.cols) throw new Error("Invalid raw_prints.json payload");
        const extraCols = Array.isArray(json.extra_native_cols) ? json.extra_native_cols : [];
        state.rawPrints = { dicts: json.dicts, cols: json.cols, count, extraCols, isFallback: false };
        renderRawColsMenu();
        return state.rawPrints;
      })
      .catch(() => {
        state.rawPrints = buildFallbackRawPrints();
        return state.rawPrints;
      })
      .finally(() => {
        state.rawPrintsLoading = false;
        if (state.activeTab === "database" && state.dbMode === "raw") {
          renderRawDatabaseView();
        }
      });

    return state.rawPrintsPromise;
  }

  function pickEntityDisplayName(memberNames, entityKey) {
    if (entityKey === "AT AND T") return "AT&T";
    const uniq = [...new Set(memberNames.map((n) => String(n || "").trim()).filter(Boolean))];
    if (uniq.length === 1) return uniq[0];
    const isMixedCase = (n) => /[a-z]/.test(n) && /[A-Z]/.test(n);
    const nonSub = uniq.filter((n) => !/\(Sub\)\s*$/i.test(n));
    const pool = nonSub.length ? nonSub : uniq;
    const mixed = pool.filter(isMixedCase);
    if (mixed.length) {
      const substantive = mixed.filter((n) => n.length > 4);
      const bestList = substantive.length ? substantive : mixed;
      return [...bestList].sort((a, b) => a.length - b.length || a.localeCompare(b))[0];
    }
    return entityKey
      .split(" ")
      .map((tok) => {
        if (tok === "AND") return "&";
        if (ENTITY_ACRONYMS.has(tok) || (tok.length <= 3 && !/[AEIOU]/.test(tok))) return tok;
        return tok.charAt(0) + tok.slice(1).toLowerCase();
      })
      .join(" ");
  }

  function syncDbGroupCheckboxes() {
    const sumCb = el("dbGroupByEntityCb");
    const rawCb = el("dbRawGroupCb");
    const rawSel = el("dbRawGroupBySelect");
    if (state.dbMode === "summary" && state.dbGroupMode === "issuer") {
      state.dbGroupMode = "none";
    }
    if (sumCb) {
      sumCb.checked = state.dbGroupMode === "entity";
      sumCb.closest(".db-group-check")?.classList.toggle("is-checked", sumCb.checked);
    }
    if (rawCb) {
      const isGrouped = state.dbGroupMode === "entity" || state.dbGroupMode === "issuer";
      rawCb.checked = isGrouped;
      rawCb.closest(".db-group-check")?.classList.toggle("is-checked", isGrouped);
      if (rawSel) {
        rawSel.disabled = !isGrouped;
        if (isGrouped) rawSel.value = state.dbGroupMode;
      }
    } else if (rawSel) {
      rawSel.disabled = true;
    }
  }

  function setDbMode(mode) {
    state.dbMode = mode === "raw" ? "raw" : "summary";
    state.dbPage = 1;
    state.dbCollapsedGroups.clear();
    const isRaw = state.dbMode === "raw";
    syncDbGroupCheckboxes();
    closePerfEditPopover();
    if (isRaw && state.dbSumColsOpen) setDbSumColsOpen(false);
    if (!isRaw && state.rawColsOpen) setRawColsOpen(false);

    const btnSum = el("dbModeSummaryBtn");
    const btnRaw = el("dbModeRawBtn");
    if (btnSum) {
      btnSum.classList.toggle("active", !isRaw);
      btnSum.setAttribute("aria-selected", String(!isRaw));
    }
    if (btnRaw) {
      btnRaw.classList.toggle("active", isRaw);
      btnRaw.setAttribute("aria-selected", String(isRaw));
    }

    document.querySelectorAll(".db-summary-only").forEach((n) => n.classList.toggle("hidden", isRaw));
    document.querySelectorAll(".db-raw-only").forEach((n) => n.classList.toggle("hidden", !isRaw));
    const tbl = el("dbTable");
    if (tbl) tbl.classList.toggle("db-raw-mode", isRaw);

    const sub = el("dbSubtitle");
    if (sub) {
      sub.textContent = isRaw
        ? "Cumulative spreadsheet of every DTCC SEC print and original CSV column alongside solved spread & Data Flags."
        : "Check the Watchlist box on any row to include that issuer in Spread Trends and Latest Grid.";
    }
    const notice = el("dbRawNotice");
    if (notice && !isRaw) notice.classList.add("hidden");
    el("dbMetricTooltip")?.classList.add("hidden");

    const l1 = el("dbKpiLabel1");
    const l2 = el("dbKpiLabel2");
    const l3 = el("dbKpiLabel3");
    const l4 = el("dbKpiLabel4");
    if (isRaw) {
      if (l1) l1.textContent = "Matching Prints";
      if (l2) l2.textContent = "Unique Issuers";
      if (l3) l3.textContent = "Filtered 5Y Median";
      if (l4) l4.textContent = "Total Raw Dataset";
    } else {
      if (l1) l1.textContent = "Issuers in View";
      if (l2) l2.textContent = "Prints in View";
      if (l3) l3.textContent = "Market 5Y Median";
      if (l4) l4.textContent = "On Watchlist";
    }

    updateDbFiltersSummary();
    renderDatabaseView();
  }

  function renderDatabaseView() {
    if (state.dbMode === "raw") {
      renderRawDatabaseView();
      return;
    }

    const dbf = getDbFilters();
    updateDbFiltersSummary();
    buildDatabaseRows(dbf);
    renderDbMultiDropdown("ufroFlags");

    const filtered = state.dbAllRows.filter((r) => {
      if (dbf.searchQ && !r.issuer.toLowerCase().includes(dbf.searchQ)) return false;
      const printCount = dbf.minPrintsWindow
        ? countPrintsInWindow(r, dbf.minPrintsWindow, "ALL")
        : r.total_prints;
      if (printCount < dbf.minPrints) return false;
      if (!matchesDbIssuerFilters(r.issuer, r.tierKey, dbf)) return false;
      return true;
    });

    state.dbFilteredRows = filtered;

    el("dbKpiIssuers").textContent = filtered.length.toLocaleString();
    const filteredPrints = filtered.reduce((acc, r) => acc + r.total_prints, 0);
    el("dbKpiPrints").textContent = filteredPrints.toLocaleString();
    const spreads5y = filtered.map((r) => r["5Y"]).filter((v) => v !== null && v !== undefined && Number.isFinite(v));
    el("dbKpiMedian5y").textContent = spreads5y.length ? `${fmtNum(median(spreads5y), 1)} bps` : "—";
    el("dbKpiWatched").textContent = `${state.selectedIssuers.size.toLocaleString()} selected`;

    renderDatabaseTable();
  }

  function renderRawDatabaseView() {
    const notice = el("dbRawNotice");
    if (!state.rawPrints) {
      el("dbResultMeta").textContent = "Loading Raw Prints…";
      el("dbTableHead").innerHTML = "";
      el("dbTableBody").innerHTML = "";
      el("dbEmpty").classList.add("hidden");
      ensureRawPrintsLoaded();
      return;
    }

    const { dicts, cols, count, isFallback } = state.rawPrints;
    if (notice) {
      if (isFallback) {
        notice.textContent = "data/raw_prints.json is not present locally — showing fallback columns from cds_data.json. Run scripts/build_data.py (or let GitHub Actions deploy) for all 31 original DTCC CSV columns.";
        notice.className = "db-raw-notice is-info";
      } else {
        notice.className = "db-raw-notice hidden";
      }
    }

    const dbf = getDbFilters();
    updateDbFiltersSummary();
    buildDatabaseRows(dbf);
    renderDbMultiDropdown("ufroFlags");

    const searchQ = dbf.searchQ;
    const actionFilter = dbf.actionFilter;

    const dIss = dicts.issuer;
    const dTen = dicts.tenor_bucket;
    const dSrc = dicts.pricing_source;
    const dAct = dicts.action;
    const dEvt = dicts.event_type;
    const dAsset = dicts.asset_name;
    const dUpiU = dicts.upi_underlier;
    const dUid = dicts.underlier_id;
    const dUpi = dicts.upi;
    const dRep = dicts.report_date;
    const dSf = dicts.flag_subflags;

    const cIss = cols.issuer;
    const cTen = cols.tenor_bucket;
    const cSrc = cols.pricing_source;
    const cAct = cols.action;
    const cEvt = cols.event_type;
    const cCap = cols.is_capped;
    const cSpr = cols.par_spread_bps;
    const cAsset = cols.asset_name;
    const cUpiU = cols.upi_underlier;
    const cUid = cols.underlier_id;
    const cUpi = cols.upi;
    const cRep = cols.report_date;
    const cDis = cols.dissem_id;
    const cExecTs = cols.exec_ts;
    const cEvTs = cols.event_ts;
    const cSf = cols.flag_subflags;
    const needRepDate = Boolean(dbf.reportedSince);
    const parsedSfDict = Array.isArray(dSf) ? dSf.map((s) => parseSubflagsStr(s)) : null;

    // Precompute per-issuer grouping & quality mask for fast filtering over 130k+ prints
    const issOk = new Uint8Array(dIss.length);
    for (let i = 0; i < dIss.length; i++) {
      const iss = dIss[i];
      const dbRow = state.dbRowByIssuer.get(iss);
      const tierKey = dbRow ? dbRow.tierKey : "na";
      issOk[i] = matchesDbIssuerFilters(iss, tierKey, dbf) ? 1 : 0;
    }

    const indices = [];
    const uniqIss = new Set();
    const spr5y = [];
    for (let idx = 0; idx < count; idx++) {
      const iIdx = cIss[idx];
      if (!issOk[iIdx]) continue;

      const ten = dTen[cTen[idx]];
      const src = dSrc[cSrc[idx]];
      const spr = cSpr[idx];
      let repDate = "";
      if (needRepDate) {
        repDate = dRep[cRep[idx]];
        if (!repDate) {
          const tsFallback = cEvTs?.[idx] ?? cExecTs?.[idx];
          if (tsFallback !== null && tsFallback !== undefined && Number.isFinite(tsFallback)) {
            repDate = new Date(tsFallback * 1000).toISOString().slice(0, 10);
          }
        }
      }
      const sfs = parsedSfDict && cSf
        ? parsedSfDict[cSf[idx]]
        : inferFallbackSubflags(src, dAct[cAct[idx]], dEvt ? dEvt[cEvt[idx]] : "");
      if (!matchesDbPrintFilter(ten, src, cCap[idx] === 1, spr, repDate, dbf, sfs)) continue;

      if (actionFilter === "newt" && dAct[cAct[idx]] !== "NEWT") continue;
      else if (actionFilter === "amended" && dAct[cAct[idx]] !== "CORR") continue;
      else if (actionFilter === "bilateral") {
        const a = dAct[cAct[idx]];
        if (!["MODI", "TERM", "EXER", "REVI"].includes(a)) continue;
      }

      if (searchQ) {
        const hit =
          dIss[iIdx].toLowerCase().includes(searchQ) ||
          dAsset[cAsset[idx]].toLowerCase().includes(searchQ) ||
          dUpiU[cUpiU[idx]].toLowerCase().includes(searchQ) ||
          dUid[cUid[idx]].toLowerCase().includes(searchQ) ||
          cDis[idx].toLowerCase().includes(searchQ) ||
          dUpi[cUpi[idx]].toLowerCase().includes(searchQ) ||
          dRep[cRep[idx]].toLowerCase().includes(searchQ);
        if (!hit) continue;
      }

      indices.push(idx);
      uniqIss.add(iIdx);
      if (ten === "5Y" && spr !== null && Number.isFinite(spr) && spr > 0 && spr <= 50000 && !isBilateralAction(src) && !isLifecycleUnpriced(src) && !isChumBucket(src) && spr5y.length < 25000) spr5y.push(spr);
    }

    state.dbRawIndices = indices;

    el("dbKpiIssuers").textContent = indices.length.toLocaleString();
    el("dbKpiPrints").textContent = uniqIss.size.toLocaleString();
    el("dbKpiMedian5y").textContent = spr5y.length ? `${fmtNum(median(spr5y), 1)} bps` : "—";
    el("dbKpiWatched").textContent = `${count.toLocaleString()} rows`;

    renderRawDatabaseTable();
  }

  function rawColValueForSort(colKey, idx) {
    const { dicts, cols } = state.rawPrints;
    if (colKey === "ufro_flags") {
      const src = dicts.pricing_source[cols.pricing_source[idx]];
      return computeFlagRank(
        src === "ufro_ambiguous",
        isFlaggedCappedUfro(src, cols.is_capped[idx] === 1),
        isBilateralAction(src),
        isChumBucket(src),
        isLifecycleUnpriced(src)
      );
    }
    if (colKey === "is_sub" || colKey === "exact_5m_fingerprint") return cols[colKey]?.[idx] || 0;
    if (colKey === "dissem_id" || colKey === "orig_id") return cols[colKey][idx] || "";
    if (dicts[colKey]) return dicts[colKey][cols[colKey][idx]] || "";
    return cols[colKey][idx];
  }

  function renderRawDatabaseTable() {
    if (!state.rawPrints) return;
    const { dicts, cols } = state.rawPrints;
    const { dbRawSort } = state;
    const indices = state.dbRawIndices;

    const allSpecs = getAllRawColSpecs();
    const visibleSpecs = getActiveRawColSpecs();
    const sortSpec = allSpecs.find((c) => c.key === dbRawSort.col) || visibleSpecs[0];
    const dir = dbRawSort.asc ? 1 : -1;
    const isStrSort = sortSpec.kind === "dict" || sortSpec.kind === "str" || sortSpec.kind === "src" || sortSpec.kind === "subflags";
    const key = sortSpec.key;

    if (indices.length > 1) {
      if (key === "ufro_flags") {
        const dSrc = dicts.pricing_source;
        const cSrc = cols.pricing_source;
        const cCap = cols.is_capped;
        indices.sort((a, b) => {
          const sa = dSrc[cSrc[a]];
          const sb = dSrc[cSrc[b]];
          const va = computeFlagRank(
            sa === "ufro_ambiguous",
            isFlaggedCappedUfro(sa, cCap[a] === 1),
            isBilateralAction(sa),
            isChumBucket(sa),
            isLifecycleUnpriced(sa)
          );
          const vb = computeFlagRank(
            sb === "ufro_ambiguous",
            isFlaggedCappedUfro(sb, cCap[b] === 1),
            isBilateralAction(sb),
            isChumBucket(sb),
            isLifecycleUnpriced(sb)
          );
          return (va - vb) * dir;
        });
      } else if (sortSpec.kind === "subflags") {
        const dSf = dicts.flag_subflags;
        const cSf = cols.flag_subflags;
        const labelCache = Array.isArray(dSf)
          ? dSf.map((s) => parseSubflagsStr(s).map((k) => getSubflagLabel(k)).join("; "))
          : [];
        indices.sort((a, b) => {
          const va = cSf ? (labelCache[cSf[a]] || "") : "";
          const vb = cSf ? (labelCache[cSf[b]] || "") : "";
          if (!va && !vb) return 0;
          if (!va) return 1;
          if (!vb) return -1;
          return va.localeCompare(vb) * dir;
        });
      } else if (isStrSort) {
        const dArr = dicts[key];
        const cArr = cols[key];
        indices.sort((a, b) => {
          const va = dArr ? dArr[cArr[a]] : cArr[a];
          const vb = dArr ? dArr[cArr[b]] : cArr[b];
          if (!va && !vb) return 0;
          if (!va) return 1;
          if (!vb) return -1;
          return va.localeCompare(vb) * dir;
        });
      } else {
        const cArr = cols[key];
        indices.sort((a, b) => {
          const va = cArr[a];
          const vb = cArr[b];
          const aNull = va === null || va === undefined;
          const bNull = vb === null || vb === undefined;
          if (aNull && bNull) return 0;
          if (aNull) return 1;
          if (bNull) return -1;
          return (va - vb) * dir;
        });
      }
    }

    const reqSize = Number(el("dbPageSize")?.value) || 0;
    const pageSize = reqSize > 0 ? Math.min(reqSize, 500) : 500;
    const thead = el("dbTableHead");
    const tbody = el("dbTableBody");
    const emptyEl = el("dbEmpty");
    const totalRows = indices.length;

    if (totalRows === 0) {
      el("dbResultMeta").textContent = "Raw DTCC Prints (0 matching)";
      el("dbPageInfo").textContent = "Page 1 of 1";
      el("dbPrevPage").disabled = true;
      el("dbNextPage").disabled = true;
      thead.innerHTML = "";
      tbody.innerHTML = "";
      emptyEl.textContent = "No raw DTCC prints match the current filters.";
      emptyEl.classList.remove("hidden");
      return;
    }

    emptyEl.classList.add("hidden");
    renderRawColsMenu();
    thead.innerHTML = `<tr><th class="raw-copy-col" title="Copy print attributes as JSON" aria-label="Copy JSON"></th>${visibleSpecs.map((c) => {
      const arrow = dbRawSort.col === c.key ? (dbRawSort.asc ? " ▲" : " ▼") : "";
      const thCls = [c.num ? "num" : "", c.cls || "", c.derived ? "raw-derived-col" : ""].filter(Boolean).join(" ");
      const tipText = c.derived
        ? `${c.title ? `${c.title} · ` : ""}Tool-Derived column (computed by DTCC CDS Terminal)`
        : c.title || "Native DTCC CSV column";
      return `<th class="${thCls}" data-dbsort="${escapeHtml(c.key)}" title="${escapeHtml(tipText)}">${escapeHtml(c.label)}${arrow}</th>`;
    }).join("")}</tr>`;

    const renderRawPrintRow = (idx, isMember, isLastMember = false) => {
      const src = dicts.pricing_source[cols.pricing_source[idx]];
      const act = dicts.action?.[cols.action?.[idx]] || "";
      const evt = dicts.event_type?.[cols.event_type?.[idx]] || "";
      const iss = dicts.issuer[cols.issuer[idx]];
      const sfRaw = dicts.flag_subflags && cols.flag_subflags ? dicts.flag_subflags[cols.flag_subflags[idx]] : "";
      const sfKeys = sfRaw ? parseSubflagsStr(sfRaw) : inferFallbackSubflags(src, act, evt);
      const isUnp = isLifecycleUnpriced(src);
      const isAmb = src === "ufro_ambiguous";
      const isCapU = isFlaggedCappedUfro(src, cols.is_capped[idx] === 1);
      const isBilat = isBilateralAction(src);
      const isChum = isChumBucket(src);
      const fmtSfTip = (prefix) => {
        const hits = sfKeys.filter((k) => k.startsWith(`${prefix}:`)).map((k) => getSubflagLabel(k));
        return hits.length ? ` — ${hits.join(", ")}` : "";
      };
      const copyCell = `<td class="raw-copy-col"><button type="button" class="raw-copy-btn" data-raw-idx="${idx}" title="Copy all print attributes as JSON" aria-label="Copy print as JSON">${RAW_COPY_SVG}</button></td>`;
      const cells = visibleSpecs.map((c) => {
        const dCls = c.derived ? " raw-derived-col" : "";
        if (c.key === "exec_ts" || c.key === "event_ts") {
          const v = cols[c.key][idx];
          return `<td>${v !== null && v !== undefined ? escapeHtml(fmtLocalDateTime(v, { withYear: true, withSeconds: true })) : "—"}</td>`;
        }
        if (c.key === "issuer") {
          return `<td class="raw-sticky-col${dCls}"><div class="issuer-cell-wrap"><button type="button" class="chart-jump-btn" data-chart-issuer="${escapeHtml(iss)}" title="Open ${escapeHtml(iss)} in TradingView Chart">📈</button><div class="issuer-name" title="${escapeHtml(iss)}">${escapeHtml(iss)}</div></div></td>`;
        }
        if (c.key === "ufro_flags") {
          const unpTip = isUnp ? `Unpriced Print: Yes${fmtSfTip("unpriced")}` : "Unpriced Print: No";
          const ambTip = isAmb ? "Ambiguous UFRO: Yes" : "Ambiguous UFRO: No";
          const capTip = isCapU ? "Unverified Capped UFRO: Yes" : "Unverified Capped UFRO: No";
          const bilatTip = isBilat ? `Bilateral Action Type: Yes${fmtSfTip("bilateral")}` : "Bilateral Action Type: No";
          const chumTip = isChum ? "Chum Bucket: Yes" : "Chum Bucket: No";
          return `<td class="ufro-flags-col${dCls}"><span class="ufro-flags-wrap">
            <span class="ufro-flag-icon${isUnp ? " is-active is-flag-unpriced" : ""}" title="${escapeHtml(unpTip)}">${RAW_FLAG_SVG}</span>
            <span class="ufro-flag-icon${isAmb ? " is-active" : ""}" title="${escapeHtml(ambTip)}">${RAW_FLAG_SVG}</span>
            <span class="ufro-flag-icon${isCapU ? " is-active is-flag-capped" : ""}" title="${escapeHtml(capTip)}">${RAW_FLAG_SVG}</span>
            <span class="ufro-flag-icon${isBilat ? " is-active is-flag-bilateral" : ""}" title="${escapeHtml(bilatTip)}">${RAW_FLAG_SVG}</span>
            <span class="ufro-flag-icon${isChum ? " is-active is-flag-chum" : ""}" title="${escapeHtml(chumTip)}">${RAW_FLAG_SVG}</span>
          </span></td>`;
        }
        if (c.key === "flag_subflags") {
          if (!sfKeys.length) return `<td class="${dCls.trim()}">—</td>`;
          const pills = sfKeys
            .map((k) => {
              const pCls = k.startsWith("unpriced:") ? " is-unpriced" : k.startsWith("bilateral:") ? " is-bilateral" : "";
              return `<span class="raw-subflag-pill${pCls}" title="${escapeHtml(k)}">${escapeHtml(getSubflagLabel(k))}</span>`;
            })
            .join("");
          return `<td class="${dCls.trim()}"><span class="raw-subflag-list">${pills}</span></td>`;
        }
        if (c.key === "pricing_source") {
          const pCls = isUnp
            ? " is-unpriced"
            : isBilat
            ? " is-bilateral"
            : isChum
            ? " is-chum"
            : isAmb
            ? " is-ambig"
            : RAW_EXACT_SOURCES.has(src)
            ? " is-exact"
            : "";
          return `<td class="${dCls.trim()}"><span class="raw-src-pill${pCls}">${escapeHtml(src)}</span></td>`;
        }
        if (c.key === "is_sub" || c.key === "exact_5m_fingerprint") {
          return `<td class="${dCls.trim()}">${cols[c.key]?.[idx] ? "Yes" : "No"}</td>`;
        }
        if (c.kind === "num") {
          const v = cols[c.key][idx];
          return `<td class="num${dCls}">${v !== null && v !== undefined && Number.isFinite(v) ? fmtNum(v, c.dec ?? 2) : "—"}</td>`;
        }
        if (c.kind === "str") {
          const v = cols[c.key][idx];
          return `<td class="${dCls.trim()}">${v ? escapeHtml(v) : "—"}</td>`;
        }
        const v = dicts[c.key] && cols[c.key] ? dicts[c.key][cols[c.key][idx]] : "";
        const tdCls = [c.num ? "num" : "", c.derived ? "raw-derived-col" : ""].filter(Boolean).join(" ");
        return `<td${tdCls ? ` class="${tdCls}"` : ""}>${v ? escapeHtml(v) : "—"}</td>`;
      }).join("");
      const trCls = [isMember ? "db-entity-member-row" : "", isMember && isLastMember ? "db-entity-member-last" : ""].filter(Boolean).join(" ");
      return `<tr${trCls ? ` class="${trCls}"` : ""}>${copyCell}${cells}</tr>`;
    };

    if (state.dbGroupMode === "entity" || state.dbGroupMode === "issuer") {
      const byEntity = state.dbGroupMode === "entity";
      const dIss = dicts.issuer;
      const cIss = cols.issuer;
      const groupMap = new Map();

      for (const idx of indices) {
        const iss = dIss[cIss[idx]];
        const gKey = byEntity ? resolveEntityKey(iss) : iss;
        let grp = groupMap.get(gKey);
        if (!grp) {
          grp = { key: gKey, issuers: new Set(), indices: [] };
          groupMap.set(gKey, grp);
        }
        grp.issuers.add(iss);
        grp.indices.push(idx);
      }

      const groupList = [...groupMap.values()].map((g) => ({
        ...g,
        label: byEntity ? pickEntityDisplayName([...g.issuers], g.key) : g.key,
      }));

      if (byEntity && dbRawSort.col === "issuer") {
        groupList.sort((a, b) => a.label.localeCompare(b.label) * dir);
      }

      // Build virtual display items (banner for collapsed group; prints for expanded groups)
      const displayItems = [];
      for (const grp of groupList) {
        const isCollapsed = state.dbCollapsedGroups.has(grp.key);
        if (isCollapsed) {
          displayItems.push({ kind: "banner", grp, cont: false, collapsed: true });
        } else {
          for (let j = 0; j < grp.indices.length; j++) {
            displayItems.push({ kind: "row", grp, idx: grp.indices[j], isFirst: j === 0 });
          }
        }
      }

      const totalItems = displayItems.length;
      const totalPages = Math.max(1, Math.ceil(totalItems / pageSize));
      state.dbPage = Math.min(Math.max(1, state.dbPage), totalPages);
      const startIdx = (state.dbPage - 1) * pageSize;
      const endIdx = Math.min(totalItems, startIdx + pageSize);
      const pageItems = displayItems.slice(startIdx, endIdx);

      el("dbResultMeta").textContent =
        `Showing ${groupList.length.toLocaleString()} ${byEntity ? "Entities" : "Issuers"} (${totalRows.toLocaleString()} Raw Prints)${reqSize === 0 && totalItems > 500 ? " · capped at 500 rows/page" : ""}`;
      el("dbPageInfo").textContent = `Page ${state.dbPage} of ${totalPages.toLocaleString()}`;
      el("dbPrevPage").disabled = state.dbPage <= 1;
      el("dbNextPage").disabled = state.dbPage >= totalPages;

      const colspan = visibleSpecs.length + 1;
      const htmlParts = [];
      let lastGroupKey = null;
      const emitBanner = (grp, isCont, isCollapsed) => {
        const issCount = grp.issuers.size;
        const pCount = grp.indices.length;
        const caret = isCollapsed ? "▸" : "▾";
        const pillHtml = byEntity
          ? `<span class="db-banner-pill${issCount > 1 ? " is-multi" : ""}">${issCount} ${issCount === 1 ? "issuer" : "issuers"}</span>`
          : "";
        const contHtml = isCont ? `<span class="db-banner-pill">(cont.)</span>` : "";
        htmlParts.push(`<tr class="db-entity-banner-row" data-group-toggle="${escapeHtml(grp.key)}">
          <td colspan="${colspan}"><div class="db-banner-sticky">
            <span class="db-banner-caret" aria-hidden="true">${caret}</span>
            <span class="db-banner-title">${escapeHtml(grp.label)}</span>
            ${pillHtml}${contHtml}
            <span class="db-banner-meta">${pCount.toLocaleString()} ${pCount === 1 ? "print" : "prints"}</span>
          </div></td>
        </tr>`);
      };

      for (let i = 0; i < pageItems.length; i++) {
        const item = pageItems[i];
        if (item.kind === "banner") {
          emitBanner(item.grp, false, true);
          lastGroupKey = item.grp.key;
        } else {
          if (item.grp.key !== lastGroupKey) {
            emitBanner(item.grp, !item.isFirst, false);
            lastGroupKey = item.grp.key;
          }
          const nextItem = pageItems[i + 1];
          const isLastMember = !nextItem || nextItem.kind === "banner" || nextItem.grp.key !== item.grp.key;
          htmlParts.push(renderRawPrintRow(item.idx, true, isLastMember));
        }
      }
      tbody.innerHTML = htmlParts.join("");
      return;
    }

    const totalPages = Math.max(1, Math.ceil(totalRows / pageSize));
    state.dbPage = Math.min(Math.max(1, state.dbPage), totalPages);
    const startIdx = (state.dbPage - 1) * pageSize;
    const endIdx = Math.min(totalRows, startIdx + pageSize);
    const pageSlice = indices.slice(startIdx, endIdx);

    el("dbResultMeta").textContent =
      `Showing ${(startIdx + 1).toLocaleString()}–${endIdx.toLocaleString()} of ${totalRows.toLocaleString()} Raw Prints${reqSize === 0 && totalRows > 500 ? " (capped at 500/page; CSV exports all)" : ""}`;
    el("dbPageInfo").textContent = `Page ${state.dbPage} of ${totalPages.toLocaleString()}`;
    el("dbPrevPage").disabled = state.dbPage <= 1;
    el("dbNextPage").disabled = state.dbPage >= totalPages;

    tbody.innerHTML = pageSlice.map((idx) => renderRawPrintRow(idx, false)).join("");
  }

  function exportRawDatabaseCsv() {
    if (!state.rawPrints || !state.dbRawIndices.length) return;
    const { dicts, cols } = state.rawPrints;
    const visibleSpecs = getActiveRawColSpecs();
    const headers = [...visibleSpecs.map((c) => `"${c.label.replace(/"/g, '""')}"`), `"Distressed PUF Note"`];
    const lines = [headers.join(",")];
    const esc = (v) => {
      const s = v === null || v === undefined ? "" : String(v);
      return `"${s.replace(/"/g, '""')}"`;
    };
    for (const idx of state.dbRawIndices) {
      const src = dicts.pricing_source[cols.pricing_source[idx]];
      const act = dicts.action?.[cols.action?.[idx]] || "";
      const evt = dicts.event_type?.[cols.event_type?.[idx]] || "";
      const sfRaw = dicts.flag_subflags && cols.flag_subflags ? dicts.flag_subflags[cols.flag_subflags[idx]] : "";
      const sfKeys = sfRaw ? parseSubflagsStr(sfRaw) : inferFallbackSubflags(src, act, evt);
      const isUnp = isLifecycleUnpriced(src);
      const isAmb = src === "ufro_ambiguous";
      const isCapU = isFlaggedCappedUfro(src, cols.is_capped[idx] === 1);
      const isBilat = isBilateralAction(src);
      const isChum = isChumBucket(src);
      const pufVal = cols.clean_puf_pct?.[idx];
      const erVal = cols.effective_recovery?.[idx];
      const pufNote = fmtDistressedPufNote(pufVal, erVal);
      const vals = visibleSpecs.map((c) => {
        if (c.key === "exec_ts" || c.key === "event_ts") {
          const v = cols[c.key][idx];
          return v !== null && v !== undefined ? esc(fmtLocalDateTime(v, { withYear: true, withSeconds: true })) : "";
        }
        if (c.key === "ufro_flags") {
          const flags = [];
          if (isUnp) flags.push("Unpriced Print");
          if (isAmb) flags.push("Ambiguous UFRO");
          if (isCapU) flags.push("Capped UFRO");
          if (isBilat) flags.push("Bilateral");
          if (isChum) flags.push("Chum Bucket");
          return esc(flags.join(" + "));
        }
        if (c.key === "flag_subflags") {
          return esc(sfKeys.map((k) => getSubflagLabel(k)).join("; "));
        }
        if (c.key === "is_sub" || c.key === "exact_5m_fingerprint") return cols[c.key]?.[idx] ? "Yes" : "No";
        if (c.kind === "num") {
          const v = cols[c.key][idx];
          return v !== null && v !== undefined ? v : "";
        }
        if (c.kind === "str") return esc(cols[c.key][idx]);
        return esc(dicts[c.key] && cols[c.key] ? dicts[c.key][cols[c.key][idx]] : "");
      });
      vals.push(esc(pufNote));
      lines.push(vals.join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `dtcc_cds_raw_prints_${state.raw?.meta?.max_date || "latest"}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function getDbSummaryColumns(availTenors = state.dbTenors) {
    const availSet = new Set(availTenors || []);
    const activePerfCols = state.dbPerfCols.map((p) => ({
      key: `perf:${p.id}`,
      label: formatPerfLabel(p),
      num: true,
      kind: "perf",
      perf: p,
    }));
    const activePrintCols = state.dbPrintCols.map((p) => ({
      key: `prints:${p.id}`,
      label: formatPrintColLabel(p),
      num: true,
      kind: "prints",
      printCol: p,
    }));
    const orderedDefs = [
      { key: "theme", label: "Theme", num: false, kind: "theme" },
      { key: "ufroFlagRank", label: "Data Flags", num: false, cls: "ufro-flags-col", kind: "flags", title: "Flags: Red=Ambiguous UFRO · Orange=Unverified Capped UFRO · Purple=Bilateral Action · Pink=Chum Bucket" },
      { key: "tierRank", label: "Quality", num: false, kind: "tier" },
      ...TENOR_ORDER.filter((t) => availSet.has(t)).map((t) => ({ key: t, label: `${t} bps`, num: true, kind: "spread", tenor: t })),
      { key: "recoveryPct", label: "Rec %", num: true, cls: "rec-col", kind: "rec" },
      ...TENOR_ORDER.filter((t) => availSet.has(t)).map((t) => ({ key: `pd_${t}`, label: `${t} Def %`, num: true, cls: "pd-col", kind: "pd", tenor: t })),
      { key: "volumeM", label: "Volume ($M)", num: true, kind: "vol", title: "Cumulative notional volume converted to USD ($M)" },
      { key: "total_prints", label: "Prints", num: true, kind: "int" },
      { key: "primary_source", label: "Primary Source", num: false, kind: "text" },
      { key: "last_trade_ts", label: "Last Trade", num: false, kind: "date" },
    ];
    const cols = [
      { key: "watched", label: "Watchlist", num: false, cls: "watch-col", kind: "watched" },
      { key: "issuer", label: "Issuer", num: false, cls: "issuer-col", kind: "issuer" },
    ];
    const metricMode = state.dbMetricMode || "both";
    const activeSpreadKeys = TENOR_ORDER.filter((t) => availSet.has(t) && state.dbSumCols.has(t));
    const activePdKeys = TENOR_ORDER.filter((t) => availSet.has(t) && state.dbSumCols.has(`pd_${t}`));
    const forceSpread = metricMode === "spread" && activeSpreadKeys.length === 0;
    const forcePd = metricMode === "pd" && activePdKeys.length === 0;

    let insertedPerf = false;
    let insertedPrints = false;
    for (const c of orderedDefs) {
      if (metricMode === "spread" && (c.kind === "pd" || c.kind === "rec")) continue;
      if (metricMode === "pd" && c.kind === "spread") continue;
      const keepForced =
        (forceSpread && c.kind === "spread") ||
        (forcePd && (c.kind === "pd" || c.kind === "rec"));
      if (!keepForced && !state.dbSumCols.has(c.key)) continue;
      if (!insertedPerf && (c.key === "volumeM" || c.key === "total_prints" || c.key === "primary_source" || c.key === "last_trade_ts")) {
        cols.push(...activePerfCols);
        insertedPerf = true;
      }
      cols.push(c);
      if (c.key === "total_prints") {
        cols.push(...activePrintCols);
        insertedPrints = true;
      }
    }
    if (!insertedPerf) cols.push(...activePerfCols);
    if (!insertedPrints) cols.push(...activePrintCols);
    return cols;
  }

  function renderDatabaseTable() {
    const { dbFilteredRows, dbTenors, dbSort } = state;
    renderDbSumColsMenu();
    const cols = getDbSummaryColumns(dbTenors);

    const resolveSortVal = (row, colKey) => {
      if (colKey === "watched") return state.selectedIssuers.has(row.issuer) ? 1 : 0;
      if (colKey.startsWith("perf:")) return getPerfSortVal(row, colKey, "db");
      if (colKey.startsWith("prints:")) return getPrintSortVal(row, colKey, "db");
      return row[colKey];
    };

    const sorted = [...dbFilteredRows].sort((a, b) => {
      const va = resolveSortVal(a, dbSort.col);
      const vb = resolveSortVal(b, dbSort.col);
      const aNull = va === null || va === undefined || (typeof va === "number" && !Number.isFinite(va));
      const bNull = vb === null || vb === undefined || (typeof vb === "number" && !Number.isFinite(vb));
      if (aNull && bNull) return a.issuer.localeCompare(b.issuer);
      if (aNull) return 1;
      if (bNull) return -1;
      if (typeof va === "string" && typeof vb === "string") {
        return dbSort.asc ? va.localeCompare(vb) : vb.localeCompare(va);
      }
      if (va === vb) return a.issuer.localeCompare(b.issuer);
      return dbSort.asc ? va - vb : vb - va;
    });

    state.dbFilteredRows = sorted;

    const renderSummaryRow = (r, isMember, isLastMember = false) => {
      const isWatched = state.selectedIssuers.has(r.issuer);
      const refVal = r["5Y"] !== null && r["5Y"] !== undefined ? `5Y: ${fmtNum(r["5Y"], 1)}bp` : "5Y: —";
      const pdVal = r["pd_5Y"] !== null && r["pd_5Y"] !== undefined ? ` · Def: ${fmtNum(r["pd_5Y"], 1)}%` : "";
      const trCls = [
        isWatched ? "is-watched" : "",
        isMember ? "db-entity-member-row" : "",
        isMember && isLastMember ? "db-entity-member-last" : "",
      ].filter(Boolean).join(" ");

      const cells = cols.map((c) => {
        if (c.kind === "watched") {
          return `<td class="watch-col"><input type="checkbox" class="db-watch-cb" data-issuer="${escapeHtml(r.issuer)}" ${isWatched ? "checked" : ""} aria-label="Watch ${escapeHtml(r.issuer)}" /></td>`;
        }
        if (c.kind === "issuer") {
          return `<td class="issuer-col"><div class="issuer-cell-wrap"><button type="button" class="chart-jump-btn" data-chart-issuer="${escapeHtml(r.issuer)}" title="Open ${escapeHtml(r.issuer)} in TradingView Chart">📈</button><div class="issuer-name">${escapeHtml(r.issuer)}</div></div><div class="mobile-issuer-sub"><span class="sub-tier theme-badge ${r.themeCls}">${escapeHtml(r.theme)}</span> <span class="sub-tier ${r.tierCls}">${escapeHtml(r.tier)}</span><div>${escapeHtml(refVal + pdVal)}</div></div></td>`;
        }
        if (c.kind === "theme") return `<td>${themeBadgeHtml(r)}</td>`;
        if (c.kind === "flags") return `<td class="ufro-flags-col">${ufroFlagsCellHtml(r)}</td>`;
        if (c.kind === "tier") return `<td><span class="badge ${r.tierCls}">${escapeHtml(r.tier)}</span></td>`;
        if (c.kind === "spread") {
          const val = r[c.key];
          if (val === null || val === undefined) return `<td class="num">—</td>`;
          if (state.dbMetricMode === "spread") {
            return `<td class="num db-alt-cell" data-db-alt-issuer="${escapeHtml(r.issuer)}" data-db-alt-tenor="${escapeHtml(c.tenor)}" data-db-alt-showing="spread">${fmtNum(val, 1)}</td>`;
          }
          return `<td class="num">${fmtNum(val, 1)}</td>`;
        }
        if (c.kind === "rec") return `<td class="num rec-col">${r.recoveryPct}%</td>`;
        if (c.kind === "pd") {
          const val = r[c.key];
          if (val === null || val === undefined) return `<td class="num pd-col">—</td>`;
          if (state.dbMetricMode === "pd") {
            return `<td class="num pd-col db-alt-cell" data-db-alt-issuer="${escapeHtml(r.issuer)}" data-db-alt-tenor="${escapeHtml(c.tenor)}" data-db-alt-showing="pd">${fmtPdCell(val, r[c.tenor])}</td>`;
          }
          return `<td class="num pd-col">${fmtPdCell(val, r[c.tenor])}</td>`;
        }
        if (c.kind === "perf") return renderPerfCellHtml(r, c.perf);
        if (c.kind === "prints") return renderPrintCellHtml(r, c.printCol);
        if (c.kind === "vol") {
          const volTxt = r.volumeM > 0 ? `$${fmtNum(r.volumeM, 1)}M${r.hasCapped ? "+" : ""}` : "—";
          return `<td class="num">${escapeHtml(volTxt)}</td>`;
        }
        if (c.kind === "int") return `<td class="num">${r.total_prints.toLocaleString()}</td>`;
        if (c.kind === "text") return `<td>${escapeHtml(r[c.key] ?? "—")}</td>`;
        if (c.kind === "date") return `<td>${escapeHtml(r.last_trade)}</td>`;
        return `<td>${escapeHtml(r[c.key] ?? "—")}</td>`;
      }).join("");

      return `<tr class="${trCls}">${cells}</tr>`;
    };

    const pageSize = Number(el("dbPageSize")?.value) || 0;
    const thead = el("dbTableHead");
    const tbody = el("dbTableBody");
    const emptyEl = el("dbEmpty");
    const totalRows = sorted.length;

    if (totalRows === 0) {
      el("dbResultMeta").textContent = "All Issuers (0 matching)";
      el("dbPageInfo").textContent = "Page 1 of 1";
      el("dbPrevPage").disabled = true;
      el("dbNextPage").disabled = true;
      thead.innerHTML = "";
      tbody.innerHTML = "";
      emptyEl.textContent = "No issuers match the current Database filters.";
      emptyEl.classList.remove("hidden");
      return;
    }

    emptyEl.classList.add("hidden");
    thead.innerHTML = `<tr>${cols
      .map((c) => {
        const arrow = dbSort.col === c.key ? (dbSort.asc ? " ▲" : " ▼") : "";
        const thCls = [c.num ? "num" : "", c.cls || ""].filter(Boolean).join(" ");
        const lblHtml =
          c.key === "watched"
            ? `<span class="desktop-inline">Watchlist</span><span class="mobile-inline" title="Watchlist">✓</span>${arrow}`
            : c.kind === "perf"
            ? renderPerfThHtml(c, "db", arrow)
            : c.kind === "prints"
            ? renderPrintThHtml(c, "db", arrow)
            : `${escapeHtml(c.label)}${arrow}`;
        return `<th class="${thCls}" data-dbsort="${escapeHtml(c.key)}"${c.title ? ` title="${escapeHtml(c.title)}"` : ""}>${lblHtml}</th>`;
      })
      .join("")}</tr>`;

    if (state.dbGroupMode === "entity") {
      const clusterMap = new Map();
      for (const r of sorted) {
        const eKey = resolveEntityKey(r.issuer);
        let cl = clusterMap.get(eKey);
        if (!cl) {
          cl = { key: eKey, rows: [], totalPrints: 0, totalVolM: 0, hasCapped: false };
          clusterMap.set(eKey, cl);
        }
        cl.rows.push(r);
        cl.totalPrints += r.total_prints || 0;
        cl.totalVolM += r.volumeM || 0;
        if (r.hasCapped) cl.hasCapped = true;
      }

      const clusters = [...clusterMap.values()].map((cl) => ({
        ...cl,
        label: pickEntityDisplayName(cl.rows.map((x) => x.issuer), cl.key),
      }));

      const clusterVal = (cl) => {
        if (dbSort.col === "issuer") return cl.label;
        if (dbSort.col === "total_prints") return cl.totalPrints;
        if (dbSort.col === "volumeM") return cl.totalVolM;
        if (dbSort.col === "watched") return cl.rows.some((r) => state.selectedIssuers.has(r.issuer)) ? 1 : 0;
        if (dbSort.col.startsWith("perf:")) return getPerfSortVal(cl.rows[0], dbSort.col, "db");
        if (dbSort.col.startsWith("prints:")) {
          return cl.rows.reduce((sum, r) => sum + getPrintSortVal(r, dbSort.col, "db"), 0);
        }
        return cl.rows[0][dbSort.col];
      };

      clusters.sort((a, b) => {
        const va = clusterVal(a);
        const vb = clusterVal(b);
        const aNull = va === null || va === undefined || (typeof va === "number" && !Number.isFinite(va));
        const bNull = vb === null || vb === undefined || (typeof vb === "number" && !Number.isFinite(vb));
        if (aNull && bNull) return a.label.localeCompare(b.label);
        if (aNull) return 1;
        if (bNull) return -1;
        if (typeof va === "string" && typeof vb === "string") {
          return dbSort.asc ? va.localeCompare(vb) : vb.localeCompare(va);
        }
        if (va === vb) return a.label.localeCompare(b.label);
        return dbSort.asc ? va - vb : vb - va;
      });

      const totalEntities = clusters.length;
      const totalPages = pageSize > 0 ? Math.max(1, Math.ceil(totalEntities / pageSize)) : 1;
      state.dbPage = Math.min(Math.max(1, state.dbPage), totalPages);
      const startIdx = pageSize > 0 ? (state.dbPage - 1) * pageSize : 0;
      const endIdx = pageSize > 0 ? Math.min(totalEntities, startIdx + pageSize) : totalEntities;
      const pageClusters = clusters.slice(startIdx, endIdx);

      el("dbResultMeta").textContent =
        `Showing ${startIdx + 1}–${endIdx} of ${totalEntities.toLocaleString()} Entities (${totalRows.toLocaleString()} Issuers)`;
      el("dbPageInfo").textContent = `Page ${state.dbPage} of ${totalPages}`;
      el("dbPrevPage").disabled = state.dbPage <= 1;
      el("dbNextPage").disabled = state.dbPage >= totalPages;

      const colspan = cols.length;
      const parts = [];
      for (const cl of pageClusters) {
        if (cl.rows.length === 1) {
          parts.push(renderSummaryRow(cl.rows[0], false));
          continue;
        }
        const isCollapsed = state.dbCollapsedGroups.has(cl.key);
        const caret = isCollapsed ? "▸" : "▾";
        const vCount = cl.rows.length;
        const volStr = cl.totalVolM > 0 ? ` · $${fmtNum(cl.totalVolM, 1)}M${cl.hasCapped ? "+" : ""}` : "";
        parts.push(`<tr class="db-entity-banner-row" data-group-toggle="${escapeHtml(cl.key)}">
          <td colspan="${colspan}"><div class="db-banner-sticky">
            <span class="db-banner-caret" aria-hidden="true">${caret}</span>
            <span class="db-banner-title">${escapeHtml(cl.label)}</span>
            <span class="db-banner-pill is-multi">${vCount} variants</span>
            <span class="db-banner-meta">${cl.totalPrints.toLocaleString()} ${cl.totalPrints === 1 ? "print" : "prints"}${escapeHtml(volStr)}</span>
          </div></td>
        </tr>`);
        if (!isCollapsed) {
          for (let j = 0; j < cl.rows.length; j++) {
            parts.push(renderSummaryRow(cl.rows[j], true, j === cl.rows.length - 1));
          }
        }
      }
      tbody.innerHTML = parts.join("");
      return;
    }

    const totalPages = pageSize > 0 ? Math.max(1, Math.ceil(totalRows / pageSize)) : 1;
    state.dbPage = Math.min(Math.max(1, state.dbPage), totalPages);

    const startIdx = pageSize > 0 ? (state.dbPage - 1) * pageSize : 0;
    const endIdx = pageSize > 0 ? Math.min(totalRows, startIdx + pageSize) : totalRows;
    const pageRows = sorted.slice(startIdx, endIdx);

    el("dbResultMeta").textContent =
      `Showing ${startIdx + 1}–${endIdx} of ${totalRows.toLocaleString()} Issuers`;
    el("dbPageInfo").textContent = `Page ${state.dbPage} of ${totalPages}`;
    el("dbPrevPage").disabled = state.dbPage <= 1;
    el("dbNextPage").disabled = state.dbPage >= totalPages;

    tbody.innerHTML = pageRows.map((r) => renderSummaryRow(r, false)).join("");
  }

  function exportDatabaseCsv() {
    if (!state.dbFilteredRows.length) return;
    const cols = getDbSummaryColumns(state.dbTenors);
    const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const headers = cols.map((c) => esc(c.label));
    const lines = [headers.join(",")];
    for (const r of state.dbFilteredRows) {
      const vals = cols.map((c) => {
        if (c.kind === "watched") return state.selectedIssuers.has(r.issuer) ? "Yes" : "No";
        if (c.kind === "issuer") return esc(r.issuer);
        if (c.kind === "theme") return esc(r.theme);
        if (c.kind === "flags") {
          return esc([r.hasUnpriced ? "Unpriced Print" : "", r.hasAmbigUfro ? "Ambiguous UFRO" : "", r.hasCappedUfro ? "Capped UFRO" : "", r.hasBilateral ? "Bilateral" : "", r.hasChum ? "Chum Bucket" : ""].filter(Boolean).join(" + "));
        }
        if (c.kind === "tier") return esc(r.tier);
        if (c.kind === "spread") return r[c.key] !== null && r[c.key] !== undefined ? r[c.key] : "";
        if (c.kind === "rec") return r.recoveryPct;
        if (c.kind === "pd") return r[c.key] !== null && r[c.key] !== undefined ? r[c.key] : "";
        if (c.kind === "perf") {
          const m = computePerfMetric(r, c.perf);
          return m ? Number(m.value.toFixed(2)) : "";
        }
        if (c.kind === "prints") {
          return countPrintsInWindow(r, c.printCol.window, c.printCol.tenor);
        }
        if (c.kind === "vol") return r.volumeM > 0 ? r.volumeM : "";
        if (c.kind === "int") return r.total_prints;
        if (c.kind === "text") return esc(r[c.key]);
        if (c.kind === "date") return esc(r.last_trade);
        return "";
      });
      lines.push(vals.join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `dtcc_cds_database_${state.raw?.meta?.max_date || "latest"}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  function renderActiveView() {
    if (!state.raw) return;
    const filtered = computeFilteredData();
    if (state.activeTab === "trends") {
      renderTrends(filtered);
    } else if (state.activeTab === "grid") {
      renderGrid(filtered);
    } else {
      renderDatabaseView();
    }
  }

  function switchTab(tab, updateHash = true) {
    state.activeTab = tab === "grid" ? "grid" : tab === "database" ? "database" : "trends";
    el("tabBtnTrends").classList.toggle("active", state.activeTab === "trends");
    el("tabBtnGrid").classList.toggle("active", state.activeTab === "grid");
    el("tabBtnDatabase").classList.toggle("active", state.activeTab === "database");
    el("dbSubNav")?.classList.toggle("hidden", state.activeTab !== "database");
    el("viewTrends").classList.toggle("hidden", state.activeTab !== "trends");
    el("viewGrid").classList.toggle("hidden", state.activeTab !== "grid");
    el("viewDatabase").classList.toggle("hidden", state.activeTab !== "database");
    if (state.activeTab !== "database") el("dbMetricTooltip")?.classList.add("hidden");
    if (updateHash) {
      history.replaceState(null, "", `#${state.activeTab}`);
    }
    renderActiveView();
  }

  function bindEvents() {
    el("tabBtnTrends").addEventListener("click", () => switchTab("trends"));
    el("tabBtnGrid").addEventListener("click", () => switchTab("grid"));
    el("tabBtnDatabase").addEventListener("click", () => switchTab("database"));
    window.addEventListener("hashchange", () => {
      const h = location.hash.replace("#", "");
      if (h === "grid" || h === "trends" || h === "database") switchTab(h, false);
    });

    el("themeToggle").addEventListener("click", () => {
      applyTheme(state.theme === "dark" ? "light" : "dark");
    });

    // Mobile sidebar drawer
    const closeSidebar = () => {
      el("sidebar").classList.remove("open");
      el("sidebarBackdrop").classList.add("hidden");
      document.body.classList.remove("drawer-open");
    };
    el("sidebarToggle").addEventListener("click", () => {
      el("sidebar").classList.add("open");
      el("sidebarBackdrop").classList.remove("hidden");
      document.body.classList.add("drawer-open");
    });
    el("sidebarClose").addEventListener("click", closeSidebar);
    el("sidebarBackdrop").addEventListener("click", closeSidebar);
    el("sidebarCollapseBtn")?.addEventListener("click", () => applySidebarCollapsed(true));
    el("sidebarExpandBtn")?.addEventListener("click", () => applySidebarCollapsed(false));
    el("sidebarRailLabelBtn")?.addEventListener("click", () => applySidebarCollapsed(false));
    el("sidebarRailSettingsBtn")?.addEventListener("click", () => el("filterSettingsBtn")?.click());

    el("mainScroll")?.addEventListener("scroll", () => {
      if (state.perfPopover) closePerfEditPopover();
      el("dbMetricTooltip")?.classList.add("hidden");
    }, { passive: true });

    const topbarEl = document.querySelector(".topbar");
    const syncTopbarHeight = () => {
      if (!topbarEl) return;
      document.documentElement.style.setProperty("--topbar-h", `${Math.ceil(topbarEl.getBoundingClientRect().height)}px`);
    };
    syncTopbarHeight();
    if (topbarEl && typeof ResizeObserver !== "undefined") {
      new ResizeObserver(syncTopbarHeight).observe(topbarEl);
    }
    window.addEventListener("resize", syncTopbarHeight);

    let lastMobile = isMobileViewport();
    let lastCompact = isCompactViewport();
    let resizeTimer = null;
    window.addEventListener("resize", () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        const nowMobile = isMobileViewport();
        const nowCompact = isCompactViewport();
        if (nowCompact !== lastCompact) {
          lastCompact = nowCompact;
          if (!state.dbFiltersUserToggled) {
            setDbFiltersOpen(!nowCompact);
          }
        }
        if (nowMobile !== lastMobile) {
          lastMobile = nowMobile;
          if (!nowMobile) closeSidebar();
          if (state.raw && state.activeTab === "trends") {
            renderActiveView();
          }
        }
      }, 150);
    });

    // TradingView terminal controls
    el("tvModeGroup").addEventListener("click", (ev) => {
      const btn = ev.target.closest("button[data-tv-mode]");
      if (!btn) return;
      state.tv.mode = btn.dataset.tvMode;
      renderActiveView();
    });
    el("tvIssuerSelect").addEventListener("change", () => {
      state.tv.focusIssuer = el("tvIssuerSelect").value;
      renderActiveView();
    });
    el("tvWatchToggleBtn").addEventListener("click", () => {
      const iss = state.tv.focusIssuer;
      if (!iss) return;
      if (state.selectedIssuers.has(iss)) removeManualIssuer(iss);
      else addManualIssuer(iss);
      renderActiveView();
    });
    el("tvTenorGroup").addEventListener("click", (ev) => {
      const allBtn = ev.target.closest("#tvTenorAllBtn");
      if (allBtn) {
        if (state.tv.mode !== "single") return;
        const avail = TENOR_ORDER.filter((t) =>
          (state.cleanRows || []).some((r) => r.issuer === state.tv.focusIssuer && r.tenor === t)
        );
        const target = avail.length ? avail : TENOR_ORDER;
        const allOn = target.every((t) => state.tv.tenors.has(t));
        if (allOn) {
          const resetTo = target.includes(state.tv.tenor) ? state.tv.tenor : target.includes("5Y") ? "5Y" : target[0];
          state.tv.tenor = resetTo;
          state.tv.tenors = new Set([resetTo]);
        } else {
          state.tv.tenors = new Set(target);
          if (!state.tv.tenors.has(state.tv.tenor)) state.tv.tenor = target[0];
        }
        renderActiveView();
        return;
      }
      const btn = ev.target.closest("button[data-tv-tenor]");
      if (!btn) return;
      const t = btn.dataset.tvTenor;
      if (state.tv.mode !== "single") {
        state.tv.tenor = t;
      } else if (ev.altKey) {
        state.tv.tenor = t;
        state.tv.tenors = new Set([t]);
      } else {
        if (state.tv.tenors.has(t)) {
          if (state.tv.tenors.size > 1) {
            state.tv.tenors.delete(t);
            if (state.tv.tenor === t) {
              state.tv.tenor = getActiveSingleTenors()[0];
            }
          }
        } else {
          state.tv.tenors.add(t);
          state.tv.tenor = t;
        }
      }
      renderActiveView();
    });
    el("tvTenorGroup").addEventListener("dblclick", (ev) => {
      if (state.tv.mode !== "single") return;
      const btn = ev.target.closest("button[data-tv-tenor]");
      if (!btn) return;
      const t = btn.dataset.tvTenor;
      state.tv.tenor = t;
      state.tv.tenors = new Set([t]);
      renderActiveView();
    });
    el("tvStyleGroup").addEventListener("click", (ev) => {
      const btn = ev.target.closest("button[data-tv-style]");
      if (!btn) return;
      state.tv.style = btn.dataset.tvStyle;
      renderActiveView();
    });
    el("tvMetricGroup").addEventListener("click", (ev) => {
      const btn = ev.target.closest("button[data-tv-metric]");
      if (!btn) return;
      state.tv.metric = btn.dataset.tvMetric;
      renderActiveView();
    });
    el("tvScaleGroup").addEventListener("click", (ev) => {
      const btn = ev.target.closest("button[data-tv-scale]");
      if (!btn) return;
      if (state.tv.mode === "single") state.tv.singleScale = btn.dataset.tvScale;
      else state.tv.compareScale = btn.dataset.tvScale;
      renderActiveView();
    });
    el("tvToggleMa5").addEventListener("click", () => {
      state.tv.ma5 = !state.tv.ma5;
      renderActiveView();
    });
    el("tvToggleMa20").addEventListener("click", () => {
      state.tv.ma20 = !state.tv.ma20;
      renderActiveView();
    });
    el("tvToggleVol").addEventListener("click", () => {
      state.tv.showVol = !state.tv.showVol;
      renderActiveView();
    });
    el("tvFitBtn").addEventListener("click", () => {
      if (state.tv.range !== "ALL") {
        state.tv.range = "ALL";
        renderActiveView();
        return;
      }
      if (tvMainChart) tvMainChart.timeScale().fitContent();
      if (tvTapeChart) tvTapeChart.timeScale().fitContent();
    });
    el("tvShotBtn").addEventListener("click", () => {
      if (!tvMainChart) return;
      try {
        const snap = tvMainChart.takeScreenshot();
        const a = document.createElement("a");
        const nm = state.tv.mode === "single" ? state.tv.focusIssuer.replace(/[^a-z0-9]+/gi, "_") : "watchlist";
        const tPart = state.tv.mode === "single" ? getActiveSingleTenors().join("-") : state.tv.tenor;
        a.download = `dtcc_cds_${nm}_${tPart}.png`;
        a.href = snap.toDataURL("image/png");
        a.click();
      } catch (err) {
        const banner = el("errorBanner");
        banner.textContent = `Chart snapshot failed: ${err.message}`;
        banner.classList.remove("hidden");
      }
    });
    el("tvRangeGroup").addEventListener("click", (ev) => {
      const btn = ev.target.closest("button[data-tv-range]");
      if (!btn) return;
      state.tv.range = btn.dataset.tvRange;
      renderActiveView();
    });
    el("tvMainLegend").addEventListener("click", (ev) => {
      const focusBtn = ev.target.closest("button[data-focus-issuer]");
      if (focusBtn) {
        ev.stopPropagation();
        openIssuerInTvChart(focusBtn.dataset.focusIssuer, state.tv.tenor);
        return;
      }
      const chip = ev.target.closest(".tv-chip[data-cmp-issuer]");
      if (!chip) return;
      const iss = chip.dataset.cmpIssuer;
      if (state.tv.hiddenIssuers.has(iss)) state.tv.hiddenIssuers.delete(iss);
      else state.tv.hiddenIssuers.add(iss);
      renderActiveView();
    });
    el("tvTapeSources").addEventListener("click", (ev) => {
      const pill = ev.target.closest("button[data-tape-src]");
      if (!pill) return;
      const srcName = pill.dataset.tapeSrc;
      if (state.tv.hiddenSources.has(srcName)) state.tv.hiddenSources.delete(srcName);
      else state.tv.hiddenSources.add(srcName);
      renderActiveView();
    });

    // One-click "Open in Chart" jump buttons across cards & tables
    for (const hostId of ["cardsGrid", "dbTableBody", "summaryTableBody"]) {
      el(hostId).addEventListener("click", (ev) => {
        const btn = ev.target.closest(".chart-jump-btn[data-chart-issuer]");
        if (!btn) return;
        ev.stopPropagation();
        openIssuerInTvChart(btn.dataset.chartIssuer, btn.dataset.chartTenor || null);
      });
    }

    // Data Filter Settings modal
    const openFilterModal = () => el("filterSettingsModal").classList.remove("hidden");
    const closeFilterModal = () => el("filterSettingsModal").classList.add("hidden");
    el("filterSettingsBtn").addEventListener("click", openFilterModal);
    el("filterSettingsClose").addEventListener("click", closeFilterModal);
    el("filterSettingsDoneBtn").addEventListener("click", closeFilterModal);
    el("filterSettingsModal").addEventListener("click", (ev) => {
      if (ev.target === el("filterSettingsModal")) closeFilterModal();
    });
    el("wlMetricSeg")?.addEventListener("click", (ev) => {
      const btn = ev.target.closest("button[data-wl-metric]");
      if (!btn) return;
      const mode = btn.dataset.wlMetric;
      if (mode !== "spread" && mode !== "pd" && mode !== "both") return;
      if (mode === state.wlMetricMode) return;
      state.wlMetricMode = mode;
      saveWlMetricMode();
      el("wlSpreadTooltip")?.classList.add("hidden");
      if (mode === "pd" && TENOR_ORDER.includes(state.wlSort.col)) {
        state.wlSort.col = `pd_${state.wlSort.col}`;
      } else if (mode === "spread") {
        if (state.wlSort.col.startsWith("pd_")) {
          state.wlSort.col = state.wlSort.col.slice(3);
        } else if (state.wlSort.col === "recoveryPct") {
          state.wlSort.col = "5Y";
        }
      }
      syncWlMetricSegUi();
      updateFilterSettingsIndicator(getFilters());
      renderWatchlistTable();
    });

    el("resetFiltersBtn").addEventListener("click", () => {
      state.wlMetricMode = "pd";
      saveWlMetricMode();
      if (TENOR_ORDER.includes(state.wlSort.col)) {
        state.wlSort.col = `pd_${state.wlSort.col}`;
      }
      syncWlMetricSegUi();
      el("outlierCap").value = "50000";
      el("hideAmbiguous").checked = true;
      el("hideCappedUfro").checked = true;
      if (el("hideBilateral")) el("hideBilateral").checked = true;
      if (el("hideChumBucket")) el("hideChumBucket").checked = true;
      el("minPrintsTop10").value = "2";
      renderActiveView();
    });

    // Filter controls inside modal
    for (const id of ["outlierCap", "hideAmbiguous", "hideCappedUfro", "hideBilateral", "hideChumBucket", "minPrintsTop10"]) {
      el(id)?.addEventListener("change", renderActiveView);
    }

    // Groupings multi-select dropdown
    const setGroupingsOpen = (open) => {
      state.groupingsOpen = open;
      el("groupingsMenu").classList.toggle("hidden", !open);
      el("groupingsTrigger").classList.toggle("open", open);
      el("groupingsTrigger").setAttribute("aria-expanded", String(open));
    };
    const resetWatchlistDefault = () => {
      state.selectedGroupings = new Set(DEFAULT_GROUPINGS);
      state.manualAdded.clear();
      state.manualRemoved.clear();
      renderActiveView();
    };
    const clearWatchlistAll = () => {
      state.selectedGroupings.clear();
      state.manualAdded.clear();
      state.manualRemoved.clear();
      renderActiveView();
    };

    const setWlColsOpen = (open) => {
      state.wlColsOpen = open;
      el("wlColsMenu").classList.toggle("hidden", !open);
      el("wlColsBtn").setAttribute("aria-expanded", String(open));
    };

    el("groupingsTrigger").addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (!state.groupingsOpen && state.wlColsOpen) setWlColsOpen(false);
      setGroupingsOpen(!state.groupingsOpen);
    });
    el("groupingsMenu").addEventListener("click", (ev) => ev.stopPropagation());
    el("groupingsList").addEventListener("change", (ev) => {
      const cb = ev.target.closest('input[type="checkbox"]');
      if (!cb) return;
      const key = cb.value;
      if (cb.checked) {
        state.selectedGroupings.add(key);
        const mem = state.groupingSets.get(key);
        if (mem) {
          for (const iss of mem) state.manualRemoved.delete(iss);
        }
      } else {
        state.selectedGroupings.delete(key);
      }
      renderActiveView();
    });
    el("groupingsResetBtn").addEventListener("click", resetWatchlistDefault);
    el("groupingsClearBtn").addEventListener("click", clearWatchlistAll);
    el("resetWatchlistBtn").addEventListener("click", resetWatchlistDefault);
    el("clearWatchlistBtn").addEventListener("click", clearWatchlistAll);

    el("wlColsBtn").addEventListener("click", (ev) => {
      ev.stopPropagation();
      if (!state.wlColsOpen && state.groupingsOpen) setGroupingsOpen(false);
      setWlColsOpen(!state.wlColsOpen);
    });
    el("wlColsMenu").addEventListener("click", (ev) => ev.stopPropagation());
    const bindPerfContainer = (container) => {
      if (!container) return;
      container.addEventListener("click", (ev) => {
        const addBtn = ev.target.closest("button[data-perf-add]");
        if (addBtn) {
          ev.stopPropagation();
          addCustomPerfCol(addBtn.getAttribute("data-perf-add"));
          return;
        }
        const addPrintBtn = ev.target.closest("button[data-print-add]");
        if (addPrintBtn) {
          ev.stopPropagation();
          addCustomPrintCol(addPrintBtn.getAttribute("data-print-add"));
          return;
        }
        const delBtn = ev.target.closest("button[data-perf-del]");
        if (delBtn) {
          ev.stopPropagation();
          deleteCustomPerfCol(delBtn.getAttribute("data-perf-target"), delBtn.getAttribute("data-perf-del"));
          return;
        }
        const delPrintBtn = ev.target.closest("button[data-print-del]");
        if (delPrintBtn) {
          ev.stopPropagation();
          deleteCustomPrintCol(delPrintBtn.getAttribute("data-print-target"), delPrintBtn.getAttribute("data-print-del"));
        }
      });
      container.addEventListener("change", (ev) => {
        const sel = ev.target.closest("select[data-perf-field]");
        if (sel) {
          updateCustomPerfCol(
            sel.getAttribute("data-perf-target"),
            sel.getAttribute("data-perf-id"),
            sel.getAttribute("data-perf-field"),
            sel.value
          );
          return;
        }
        const pSel = ev.target.closest("select[data-print-field]");
        if (pSel) {
          updateCustomPrintCol(
            pSel.getAttribute("data-print-target"),
            pSel.getAttribute("data-print-id"),
            pSel.getAttribute("data-print-field"),
            pSel.value
          );
        }
      });
    };
    bindPerfContainer(el("wlColsList"));
    bindPerfContainer(el("dbSumColsList"));
    bindPerfContainer(el("perfEditPopover"));
    el("perfEditPopover")?.addEventListener("click", (ev) => ev.stopPropagation());

    el("wlColsList").addEventListener("change", (ev) => {
      const cb = ev.target.closest('input[type="checkbox"]');
      if (!cb || cb.disabled) return;
      if (cb.checked) state.wlCols.add(cb.value);
      else state.wlCols.delete(cb.value);
      saveWatchlistCols();
      renderWatchlistControls();
    });
    el("wlColsResetBtn").addEventListener("click", () => {
      state.wlCols = new Set(WL_DEFAULT_COLS);
      state.wlPerfCols = WL_DEFAULT_PERF_COLS.map((d) => ({ ...d }));
      state.wlPrintCols = WL_DEFAULT_PRINT_COLS.map((d) => ({ ...d }));
      saveWatchlistCols();
      savePerfCols(WL_PERF_COLS_KEY, state.wlPerfCols);
      savePrintCols(WL_PRINT_COLS_KEY, state.wlPrintCols);
      closePerfEditPopover();
      renderWatchlistControls();
    });

    el("watchlistTableHead").addEventListener("click", (ev) => {
      const editBtn = ev.target.closest("button.perf-th-edit-btn[data-perf-edit-id]");
      if (editBtn) {
        ev.stopPropagation();
        const t = editBtn.getAttribute("data-perf-edit-target");
        const id = editBtn.getAttribute("data-perf-edit-id");
        const kind = editBtn.getAttribute("data-custom-edit-kind") || "perf";
        if (
          state.perfPopover &&
          state.perfPopover.target === t &&
          state.perfPopover.id === id &&
          state.perfPopover.kind === kind
        ) {
          closePerfEditPopover();
        } else {
          openPerfEditPopover(t, id, editBtn, kind);
        }
        return;
      }
      const th = ev.target.closest("th[data-wlsort]");
      if (!th) return;
      const key = th.getAttribute("data-wlsort");
      if (state.wlSort.col === key) state.wlSort.asc = !state.wlSort.asc;
      else {
        state.wlSort.col = key;
        state.wlSort.asc = key === "issuer" || key === "theme" || key === "primary_source";
      }
      renderWatchlistTable();
    });

    const wlTooltip = el("wlSpreadTooltip");
    const hideWlTooltip = () => wlTooltip.classList.add("hidden");
    const positionWlTooltip = (target) => {
      const rect = target.getBoundingClientRect();
      const tw = wlTooltip.offsetWidth || 220;
      const th = wlTooltip.offsetHeight || 72;
      let left = rect.right + 10;
      if (left + tw > window.innerWidth - 8) left = Math.max(8, rect.left - tw - 10);
      let top = rect.top + rect.height / 2 - th / 2;
      top = Math.min(Math.max(8, top), window.innerHeight - th - 8);
      wlTooltip.style.left = `${left.toFixed(0)}px`;
      wlTooltip.style.top = `${top.toFixed(0)}px`;
    };
    const showWlTooltip = (target) => {
      const iss = target.getAttribute("data-wl-issuer");
      const tenor = target.getAttribute("data-wl-tenor");
      const row = state.wlRowByIssuer.get(iss);
      if (!row || !tenor) return;
      const spreadVal = tenor === row.cds_tenor && row[tenor] == null ? row.cds_spread : row[tenor];
      const pdVal = tenor === row.cds_tenor && row[`pd_${tenor}`] == null ? row.cds_pd : row[`pd_${tenor}`];
      const tierInfo = classifyTier(spreadVal);
      const cCls = creditColorClass(spreadVal, pdVal);
      const lastTradeTxt = row[`last_trade_${tenor}`] || row.last_trade || "—";
      const pufNote = fmtDistressedPufNote(row[`puf_${tenor}`], row[`eff_rec_${tenor}`]);
      const recNote = row.hasRecoveryOverride
        ? ` (Override; sector ${row.sectorRecoveryPct}%)`
        : row.isSub
        ? " (Subordinated)"
        : "";
      wlTooltip.innerHTML = `<div class="wl-tooltip-header">
          <span class="wl-tooltip-title">${escapeHtml(iss)} · ${escapeHtml(tenor)}</span>
          <span class="badge ${tierInfo.tierCls}">${escapeHtml(tierInfo.tier)}</span>
        </div>
        <div>CDS Spread: <span class="${cCls}"><b>${fmtNum(spreadVal, 1)} bps</b></span></div>
        <div>Inferred Default Odds: <span class="${cCls}">${escapeHtml(fmtPdText(pdVal))}</span></div>
        <div>Last Trade: <b>${escapeHtml(lastTradeTxt)}</b></div>
        ${pufNote ? `<div class="wl-tooltip-muted">${escapeHtml(pufNote)}</div>` : ""}
        <div class="wl-tooltip-muted">Assumed Recovery: ${row.recoveryPct}%${escapeHtml(recNote)} · LGD ${100 - row.recoveryPct}%</div>`;
      wlTooltip.classList.remove("hidden");
      positionWlTooltip(target);
    };
    const showWlThemeTooltip = (target) => {
      const iss = target.getAttribute("data-wl-theme-issuer");
      const row = state.wlRowByIssuer.get(iss);
      if (!row) return;
      const recNote = row.hasRecoveryOverride
        ? ` (Issuer Debt-Stack Override; sector default ${row.sectorRecoveryPct}%)`
        : row.isSub
        ? " (Subordinated)"
        : "";
      wlTooltip.innerHTML = `<div class="wl-tooltip-theme-head">
          <span class="groupings-theme-icon ${row.themeCls}">${themeIconSvg(row.themeKey)}</span>
          <span>${escapeHtml(row.theme)}</span>
        </div>
        <div>Assumed Recovery: <b>${row.recoveryPct}%</b>${escapeHtml(recNote)}</div>
        <div class="wl-tooltip-muted">Loss Given Default (LGD): ${100 - row.recoveryPct}%</div>`;
      wlTooltip.classList.remove("hidden");
      positionWlTooltip(target);
    };

    el("watchlistTableBody").addEventListener("click", (ev) => {
      const rmBtn = ev.target.closest("button[data-remove]");
      if (rmBtn) {
        ev.stopPropagation();
        hideWlTooltip();
        removeManualIssuer(rmBtn.getAttribute("data-remove"));
        renderActiveView();
        return;
      }
      const focusBtn = ev.target.closest("button[data-wl-focus]");
      if (focusBtn) {
        hideWlTooltip();
        openIssuerInTvChart(focusBtn.getAttribute("data-wl-focus"));
      }
    });
    el("watchlistTableBody").addEventListener("pointerover", (ev) => {
      const spreadCell = ev.target.closest(".wl-spread-cell[data-wl-issuer]");
      if (spreadCell) {
        showWlTooltip(spreadCell);
        return;
      }
      const themeBadge = ev.target.closest(".wl-theme-icon-badge[data-wl-theme-issuer]");
      if (themeBadge) showWlThemeTooltip(themeBadge);
    });
    el("watchlistTableBody").addEventListener("pointerout", (ev) => {
      if (ev.target.closest(".wl-spread-cell[data-wl-issuer], .wl-theme-icon-badge[data-wl-theme-issuer]")) {
        hideWlTooltip();
      }
    });
    el("watchlistTableWrap").addEventListener("scroll", hideWlTooltip);

    document.addEventListener("click", (ev) => {
      if (state.groupingsOpen && !ev.target.closest("#groupingsDropdownWrap")) {
        setGroupingsOpen(false);
      }
      if (state.wlColsOpen && !ev.target.closest("#wlColsWrap")) {
        setWlColsOpen(false);
      }
      if (state.dbOpenMenu && !ev.target.closest(".db-ms-wrap")) {
        setDbMultiOpen(null);
      }
      if (state.rawColsOpen && !ev.target.closest("#dbRawColsWrap")) {
        setRawColsOpen(false);
      }
      if (state.dbSumColsOpen && !ev.target.closest("#dbSumColsWrap")) {
        setDbSumColsOpen(false);
      }
      if (state.perfPopover && !ev.target.closest("#perfEditPopover") && !ev.target.closest(".perf-th-edit-btn")) {
        closePerfEditPopover();
      }
    });

    for (const id of ["primaryTenor", "priceMode", "sortGrid", "cardsPerRow"]) {
      el(id).addEventListener("input", renderActiveView);
      el(id).addEventListener("change", renderActiveView);
    }

    const cardsGridEl = el("cardsGrid");
    let activeSparkWrap = null;

    function resetSparkWrap(wrap) {
      if (!wrap) return;
      wrap.classList.remove("is-hovering");
      const lbl = wrap.querySelector(".spark-label");
      const rng = wrap.querySelector(".spark-range");
      if (lbl && lbl.dataset.default) lbl.textContent = lbl.dataset.default;
      if (rng && rng.dataset.default) {
        rng.textContent = rng.dataset.default;
        rng.className = "spark-range";
      }
    }

    function updateSparkHover(wrap, clientX) {
      const idx = Number(wrap.getAttribute("data-spark-idx"));
      const pts = state.sparkCards[idx];
      if (!pts || pts.length < 2) return;
      const svg = wrap.querySelector(".sparkline-svg");
      if (!svg) return;
      const rect = svg.getBoundingClientRect();
      if (!rect.width) return;

      const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
      const pIdx = Math.round(ratio * (pts.length - 1));
      const pt = pts[pIdx];
      const prevPt = pIdx > 0 ? pts[pIdx - 1] : null;
      const chg = prevPt ? pt.value - prevPt.value : null;

      wrap.classList.add("is-hovering");
      const guide = wrap.querySelector(".spark-guide");
      const dot = wrap.querySelector(".spark-dot");
      if (guide) {
        guide.setAttribute("x1", pt._x.toFixed(1));
        guide.setAttribute("x2", pt._x.toFixed(1));
      }
      if (dot) {
        dot.setAttribute("cx", pt._x.toFixed(1));
        dot.setAttribute("cy", pt._y.toFixed(1));
      }

      const dStr = fmtShortDate(pt.date);
      const printStr = `${pt.count} ${pt.count === 1 ? "print" : "prints"}`;
      const lbl = wrap.querySelector(".spark-label");
      if (lbl) {
        lbl.innerHTML = `<strong>${escapeHtml(dStr)}</strong> · ${fmtNum(pt.value, 1)} bps (${printStr})`;
      }

      const rng = wrap.querySelector(".spark-range");
      let chgTxt = "Start";
      let chgCls = "delta-flat";
      if (chg !== null && Number.isFinite(chg)) {
        const sign = chg >= 0 ? "+" : "";
        chgTxt = `${sign}${fmtNum(chg, 1)} vs prev`;
        chgCls = chg > 0.05 ? "delta-up" : chg < -0.05 ? "delta-down" : "delta-flat";
      }
      if (rng) {
        rng.textContent = chgTxt;
        rng.className = `spark-range ${chgCls}`;
      }

      const tip = wrap.querySelector(".spark-tooltip");
      if (tip) {
        const chgPill =
          chg !== null && Number.isFinite(chg)
            ? ` · <span class="${chgCls}">${chg >= 0 ? "+" : ""}${fmtNum(chg, 1)} bps</span>`
            : "";
        tip.innerHTML = `<strong>${escapeHtml(dStr)}</strong>: ${fmtNum(pt.value, 1)} bps (${printStr})${chgPill}`;
        const canvasW = svg.clientWidth || rect.width;
        const tipW = tip.offsetWidth || 160;
        const rawPx = (pt._x / 240) * canvasW;
        const half = tipW / 2 + 4;
        const clampedPx = canvasW > tipW + 8 ? Math.min(canvasW - half, Math.max(half, rawPx)) : canvasW / 2;
        tip.style.left = `${clampedPx.toFixed(1)}px`;
      }
    }

    cardsGridEl.addEventListener("pointermove", (ev) => {
      const wrap = ev.target.closest(".sparkline-wrap[data-spark-idx]");
      if (activeSparkWrap && activeSparkWrap !== wrap) {
        resetSparkWrap(activeSparkWrap);
      }
      activeSparkWrap = wrap;
      if (wrap) updateSparkHover(wrap, ev.clientX);
    });

    cardsGridEl.addEventListener("pointerdown", (ev) => {
      const wrap = ev.target.closest(".sparkline-wrap[data-spark-idx]");
      if (wrap) {
        activeSparkWrap = wrap;
        updateSparkHover(wrap, ev.clientX);
      }
    });

    cardsGridEl.addEventListener("pointerleave", () => {
      resetSparkWrap(activeSparkWrap);
      activeSparkWrap = null;
    });

    cardsGridEl.addEventListener("pointercancel", () => {
      resetSparkWrap(activeSparkWrap);
      activeSparkWrap = null;
    });

    document.addEventListener("pointerdown", (ev) => {
      if (activeSparkWrap && !ev.target.closest(".sparkline-wrap[data-spark-idx]")) {
        resetSparkWrap(activeSparkWrap);
        activeSparkWrap = null;
      }
    });

    el("summaryTableHead").addEventListener("click", (ev) => {
      const th = ev.target.closest("th[data-sort]");
      if (!th) return;
      const key = th.getAttribute("data-sort");
      if (state.tableSort.col === key) state.tableSort.asc = !state.tableSort.asc;
      else {
        state.tableSort.col = key;
        state.tableSort.asc = key === "issuer" || key === "group";
      }
      renderSummaryTable();
    });

    el("exportCsvBtn").addEventListener("click", exportSummaryCsv);
    el("gridMetricMode").addEventListener("change", renderSummaryTable);

    // Database page controls
    el("dbFiltersToggle")?.addEventListener("click", () => {
      state.dbFiltersUserToggled = true;
      setDbFiltersOpen(!state.dbFiltersOpen);
    });
    el("dbFiltersResetBtn")?.addEventListener("click", () => {
      resetAllDbFilters();
    });
    el("dbViewModeSeg")?.addEventListener("click", (ev) => {
      const btn = ev.target.closest("button[data-db-mode]");
      if (!btn || btn.dataset.dbMode === state.dbMode) return;
      setDbMode(btn.dataset.dbMode);
    });
    el("dbSearch").addEventListener("input", () => {
      state.dbPage = 1;
      renderDatabaseView();
    });
    el("dbMaxSpread")?.addEventListener("input", () => {
      state.dbPage = 1;
      renderDatabaseView();
    });
    const onReportedSinceChange = () => {
      syncReportedSinceUi();
      state.dbPage = 1;
      renderDatabaseView();
    };
    el("dbReportedSince")?.addEventListener("change", onReportedSinceChange);
    el("dbReportedSince")?.addEventListener("input", onReportedSinceChange);
    el("dbReportedSinceClear")?.addEventListener("click", () => {
      const inp = el("dbReportedSince");
      if (inp) inp.value = "";
      syncReportedSinceUi();
      state.dbPage = 1;
      renderDatabaseView();
    });
    for (const [key, meta] of Object.entries(DB_MULTI_META)) {
      el(meta.trigger)?.addEventListener("click", (ev) => {
        ev.stopPropagation();
        setDbMultiOpen(state.dbOpenMenu === key ? null : key);
      });
      if (key === "ufroFlags") {
        el(meta.list)?.addEventListener("click", (ev) => {
          const expBtn = ev.target.closest("button[data-flag-expand]");
          if (!expBtn) return;
          ev.preventDefault();
          ev.stopPropagation();
          const pKey = expBtn.getAttribute("data-flag-expand");
          if (!pKey) return;
          if (state.dbExpandedFlagParents.has(pKey)) state.dbExpandedFlagParents.delete(pKey);
          else state.dbExpandedFlagParents.add(pKey);
          renderDbMultiDropdown("ufroFlags");
        });
      }
      el(meta.list)?.addEventListener("change", (ev) => {
        const cb = ev.target.closest('input[type="checkbox"]');
        if (!cb) return;
        const val = cb.value;
        if (key === "ufroFlags") {
          const selSet = state.dbMulti.ufroFlags;
          const role = cb.getAttribute("data-flag-role");
          const tree = getDynamicDataFlagTree();
          if (role === "parent") {
            const parentDef = tree.find((d) => d.key === val);
            if (cb.checked) {
              selSet.add(val);
              for (const ch of parentDef?.children || []) selSet.add(ch.key);
            } else {
              selSet.delete(val);
              for (const ch of parentDef?.children || []) selSet.delete(ch.key);
            }
          } else if (role === "child") {
            const parentKey = cb.getAttribute("data-parent-key");
            const parentDef = tree.find((d) => d.key === parentKey);
            if (cb.checked) {
              selSet.add(val);
              if (parentDef && parentDef.children.every((ch) => selSet.has(ch.key))) {
                selSet.add(parentKey);
              }
            } else {
              selSet.delete(val);
              if (parentKey) selSet.delete(parentKey);
            }
          } else if (cb.checked) {
            selSet.add(val);
          } else {
            selSet.delete(val);
          }
        } else if (cb.checked) {
          state.dbMulti[key].add(val);
        } else {
          state.dbMulti[key].delete(val);
        }
        renderDbMultiDropdown(key);
        state.dbPage = 1;
        renderDatabaseView();
      });
    }
    document.querySelectorAll(".db-ms-clear").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.getAttribute("data-db-ms-clear");
        if (!key || !state.dbMulti[key]) return;
        state.dbMulti[key].clear();
        renderDbMultiDropdown(key);
        state.dbPage = 1;
        renderDatabaseView();
      });
    });
    el("dbSumColsBtn")?.addEventListener("click", (ev) => {
      ev.stopPropagation();
      setDbSumColsOpen(!state.dbSumColsOpen);
    });
    el("dbSumColsMenu")?.addEventListener("click", (ev) => ev.stopPropagation());
    el("dbSumColsResetBtn")?.addEventListener("click", () => {
      state.dbSumCols = new Set(DB_SUM_DEFAULT_COLS);
      state.dbPerfCols = DB_DEFAULT_PERF_COLS.map((d) => ({ ...d }));
      state.dbPrintCols = DB_DEFAULT_PRINT_COLS.map((d) => ({ ...d }));
      saveDbSumCols();
      savePerfCols(DB_PERF_COLS_KEY, state.dbPerfCols);
      savePrintCols(DB_PRINT_COLS_KEY, state.dbPrintCols);
      closePerfEditPopover();
      renderDbSumColsMenu();
      if (state.dbMode === "summary") renderDatabaseTable();
    });
    el("dbSumColsAllBtn")?.addEventListener("click", () => {
      state.dbSumCols = new Set(DB_SUM_COL_DEFS.map((c) => c.key));
      saveDbSumCols();
      renderDbSumColsMenu();
      if (state.dbMode === "summary") renderDatabaseTable();
    });
    el("dbSumColsList")?.addEventListener("change", (ev) => {
      const cb = ev.target.closest('input[type="checkbox"]');
      if (!cb || cb.disabled) return;
      if (cb.checked) state.dbSumCols.add(cb.value);
      else state.dbSumCols.delete(cb.value);
      saveDbSumCols();
      renderDbSumColsMenu();
      if (state.dbMode === "summary") renderDatabaseTable();
    });

    el("dbRawColsBtn")?.addEventListener("click", (ev) => {
      ev.stopPropagation();
      setRawColsOpen(!state.rawColsOpen);
    });
    el("dbRawColsResetBtn")?.addEventListener("click", () => {
      state.rawVisibleCols = new Set(RAW_DEFAULT_COL_KEYS);
      saveRawVisibleCols();
      renderRawColsMenu();
      if (state.dbMode === "raw") renderRawDatabaseTable();
    });
    el("dbRawColsAllBtn")?.addEventListener("click", () => {
      state.rawVisibleCols = new Set(getAllRawColSpecs().map((c) => c.key));
      saveRawVisibleCols();
      renderRawColsMenu();
      if (state.dbMode === "raw") renderRawDatabaseTable();
    });
    el("dbRawColsList")?.addEventListener("change", (ev) => {
      const cb = ev.target.closest('input[type="checkbox"]');
      if (!cb) return;
      if (!state.rawVisibleCols) state.rawVisibleCols = loadRawVisibleCols();
      if (cb.checked) state.rawVisibleCols.add(cb.value);
      else if (state.rawVisibleCols.size > 1) state.rawVisibleCols.delete(cb.value);
      else cb.checked = true;
      saveRawVisibleCols();
      renderRawColsMenu();
      if (state.dbMode === "raw") renderRawDatabaseTable();
    });
    el("dbMinPrints")?.addEventListener("input", () => {
      state.dbPage = 1;
      renderDatabaseView();
    });
    el("dbMinPrintsWindow")?.addEventListener("change", () => {
      syncMinPrintsWindowUi();
      state.dbPage = 1;
      renderDatabaseView();
    });
    for (const id of ["dbMinPrints", "dbPageSize", "dbMaxSpread", "dbRawAction"]) {
      el(id)?.addEventListener("change", () => {
        state.dbPage = 1;
        renderDatabaseView();
      });
    }
    el("dbPrevPage").addEventListener("click", () => {
      if (state.dbPage > 1) {
        state.dbPage -= 1;
        if (state.dbMode === "raw") renderRawDatabaseTable();
        else renderDatabaseTable();
      }
    });
    el("dbNextPage").addEventListener("click", () => {
      state.dbPage += 1;
      if (state.dbMode === "raw") renderRawDatabaseTable();
      else renderDatabaseTable();
    });
    el("dbTableHead").addEventListener("click", (ev) => {
      const editBtn = ev.target.closest("button.perf-th-edit-btn[data-perf-edit-id]");
      if (editBtn) {
        ev.stopPropagation();
        const t = editBtn.getAttribute("data-perf-edit-target");
        const id = editBtn.getAttribute("data-perf-edit-id");
        const kind = editBtn.getAttribute("data-custom-edit-kind") || "perf";
        if (
          state.perfPopover &&
          state.perfPopover.target === t &&
          state.perfPopover.id === id &&
          state.perfPopover.kind === kind
        ) {
          closePerfEditPopover();
        } else {
          openPerfEditPopover(t, id, editBtn, kind);
        }
        return;
      }
      const th = ev.target.closest("th[data-dbsort]");
      if (!th) return;
      const key = th.getAttribute("data-dbsort");
      if (state.dbMode === "raw") {
        if (state.dbRawSort.col === key) state.dbRawSort.asc = !state.dbRawSort.asc;
        else {
          state.dbRawSort.col = key;
          const spec = getAllRawColSpecs().find((c) => c.key === key);
          state.dbRawSort.asc = Boolean(spec && (spec.kind === "dict" || spec.kind === "str" || spec.kind === "src"));
        }
        state.dbPage = 1;
        renderRawDatabaseTable();
      } else {
        if (state.dbSort.col === key) state.dbSort.asc = !state.dbSort.asc;
        else {
          state.dbSort.col = key;
          state.dbSort.asc = key === "issuer" || key === "primary_source";
        }
        state.dbPage = 1;
        renderDatabaseTable();
      }
    });
    el("dbMetricSeg")?.addEventListener("click", (ev) => {
      const btn = ev.target.closest("button[data-db-metric]");
      if (!btn) return;
      const mode = btn.dataset.dbMetric;
      if (mode !== "spread" && mode !== "pd" && mode !== "both") return;
      if (mode === state.dbMetricMode) return;
      state.dbMetricMode = mode;
      saveDbMetricMode();
      el("dbMetricTooltip")?.classList.add("hidden");
      if (mode === "pd" && TENOR_ORDER.includes(state.dbSort.col)) {
        state.dbSort.col = `pd_${state.dbSort.col}`;
      } else if (mode === "spread") {
        if (state.dbSort.col.startsWith("pd_")) {
          state.dbSort.col = state.dbSort.col.slice(3);
        } else if (state.dbSort.col === "recoveryPct") {
          state.dbSort.col = state.dbTenors.includes("5Y") ? "5Y" : (state.dbTenors[0] || "5Y");
        }
      }
      syncDbMetricSegUi();
      renderDatabaseTable();
    });

    const dbMetricTip = el("dbMetricTooltip");
    const hideDbMetricTooltip = () => dbMetricTip?.classList.add("hidden");
    const positionDbMetricTooltip = (target) => {
      if (!dbMetricTip) return;
      const rect = target.getBoundingClientRect();
      const tw = dbMetricTip.offsetWidth || 210;
      const th = dbMetricTip.offsetHeight || 54;
      let left = rect.left + rect.width / 2 - tw / 2;
      left = Math.min(Math.max(8, left), window.innerWidth - tw - 8);
      let top = rect.top - th - 8;
      if (top < 8) top = Math.min(window.innerHeight - th - 8, rect.bottom + 8);
      dbMetricTip.style.left = `${left.toFixed(0)}px`;
      dbMetricTip.style.top = `${top.toFixed(0)}px`;
    };
    const showDbMetricTooltip = (target) => {
      if (!dbMetricTip || state.dbMode !== "summary" || state.dbMetricMode === "both") {
        hideDbMetricTooltip();
        return;
      }
      const iss = target.getAttribute("data-db-alt-issuer");
      const tenor = target.getAttribute("data-db-alt-tenor");
      const showing = target.getAttribute("data-db-alt-showing");
      const row = state.dbRowByIssuer.get(iss);
      if (!row || !tenor) return;
      const sprVal = row[tenor];
      const pdVal = row[`pd_${tenor}`];
      const cCls = creditColorClass(sprVal, pdVal);
      if (showing === "pd") {
        dbMetricTip.innerHTML = `<div class="wl-tooltip-title">${escapeHtml(row.issuer)} · ${escapeHtml(tenor)}</div>
          <div>${escapeHtml(tenor)} CDS Spread: <span class="${cCls}"><b>${fmtNum(sprVal, 1)} bps</b></span></div>`;
      } else {
        const effR = row[`eff_rec_${tenor}`];
        const usedRecPct =
          effR !== null && effR !== undefined && Number.isFinite(effR) && effR < row.recovery
            ? Math.round(effR * 100)
            : row.recoveryPct;
        dbMetricTip.innerHTML = `<div class="wl-tooltip-title">${escapeHtml(row.issuer)} · ${escapeHtml(tenor)}</div>
          <div>${escapeHtml(tenor)} Implied Default: <span class="${cCls}"><b>${escapeHtml(fmtPdText(pdVal))}</b></span></div>
          <div class="wl-tooltip-muted">Assumed Recovery: ${usedRecPct}%</div>`;
      }
      dbMetricTip.classList.remove("hidden");
      positionDbMetricTooltip(target);
    };
    el("dbTableBody")?.addEventListener("pointerover", (ev) => {
      const cell = ev.target.closest(".db-alt-cell[data-db-alt-issuer]");
      if (cell) showDbMetricTooltip(cell);
    });
    el("dbTableBody")?.addEventListener("pointerout", (ev) => {
      if (ev.target.closest(".db-alt-cell[data-db-alt-issuer]")) hideDbMetricTooltip();
    });
    el("dbTableWrap")?.addEventListener("scroll", hideDbMetricTooltip, { passive: true });

    el("dbGroupByEntityCb")?.addEventListener("change", (ev) => {
      state.dbGroupMode = ev.target.checked ? "entity" : "none";
      state.dbCollapsedGroups.clear();
      state.dbPage = 1;
      syncDbGroupCheckboxes();
      renderDatabaseTable();
    });
    el("dbRawGroupCb")?.addEventListener("change", (ev) => {
      state.dbGroupMode = ev.target.checked ? (el("dbRawGroupBySelect")?.value || "entity") : "none";
      state.dbCollapsedGroups.clear();
      state.dbPage = 1;
      syncDbGroupCheckboxes();
      renderRawDatabaseTable();
    });
    el("dbRawGroupBySelect")?.addEventListener("change", (ev) => {
      if (!el("dbRawGroupCb")?.checked) return;
      state.dbGroupMode = ev.target.value;
      state.dbCollapsedGroups.clear();
      state.dbPage = 1;
      syncDbGroupCheckboxes();
      renderRawDatabaseTable();
    });
    el("dbTableBody").addEventListener("click", (ev) => {
      const copyBtn = ev.target.closest("button.raw-copy-btn[data-raw-idx]");
      if (copyBtn) {
        const idx = Number(copyBtn.getAttribute("data-raw-idx"));
        if (!Number.isInteger(idx) || idx < 0) return;
        const json = buildRawPrintJson(idx);
        copyTextToClipboard(json)
          .then(() => {
            if (copyBtn._copyTimer) clearTimeout(copyBtn._copyTimer);
            copyBtn.innerHTML = RAW_CHECK_SVG;
            copyBtn.classList.add("is-copied");
            copyBtn.title = "Copied JSON!";
            copyBtn._copyTimer = setTimeout(() => {
              copyBtn.innerHTML = RAW_COPY_SVG;
              copyBtn.classList.remove("is-copied");
              copyBtn.title = "Copy all print attributes as JSON";
              copyBtn._copyTimer = null;
            }, 1400);
          })
          .catch(() => {
            copyBtn.title = "Copy failed — clipboard blocked";
          });
        return;
      }
      const banner = ev.target.closest("tr.db-entity-banner-row[data-group-toggle]");
      if (!banner) return;
      const gKey = banner.getAttribute("data-group-toggle");
      if (!gKey) return;
      if (state.dbCollapsedGroups.has(gKey)) state.dbCollapsedGroups.delete(gKey);
      else state.dbCollapsedGroups.add(gKey);
      if (state.dbMode === "raw") renderRawDatabaseTable();
      else renderDatabaseTable();
    });
    el("dbTableBody").addEventListener("change", (ev) => {
      const cb = ev.target.closest(".db-watch-cb");
      if (!cb) return;
      const iss = cb.getAttribute("data-issuer");
      if (!iss) return;
      if (cb.checked) {
        addManualIssuer(iss);
        state.selectedIssuers.add(iss);
      } else {
        removeManualIssuer(iss);
        state.selectedIssuers.delete(iss);
      }
      computeFilteredData();
      const tr = cb.closest("tr");
      if (tr) tr.classList.toggle("is-watched", cb.checked);
      if (state.dbMode === "summary") {
        el("dbKpiWatched").textContent = `${state.selectedIssuers.size.toLocaleString()} selected`;
      }
      if (state.dbSort.col === "watched") {
        renderDatabaseView();
      }
    });
    el("exportDbCsvBtn").addEventListener("click", () => {
      if (state.dbMode === "raw") exportRawDatabaseCsv();
      else exportDatabaseCsv();
    });

    el("refreshBtn").addEventListener("click", triggerLiveSliceRefresh);
    el("refreshSettingsBtn").addEventListener("click", () => openRefreshModal(""));
    el("refreshModalClose").addEventListener("click", closeRefreshModal);
    el("refreshModal").addEventListener("click", (ev) => {
      if (ev.target === el("refreshModal")) closeRefreshModal();
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key !== "Escape") return;
      if (!el("filterSettingsModal").classList.contains("hidden")) {
        closeFilterModal();
      } else if (!el("refreshModal").classList.contains("hidden")) {
        closeRefreshModal();
      } else if (state.dbOpenMenu) {
        setDbMultiOpen(null);
      } else if (state.perfPopover) {
        closePerfEditPopover();
      } else if (state.dbSumColsOpen) {
        setDbSumColsOpen(false);
      } else if (state.rawColsOpen) {
        setRawColsOpen(false);
      } else if (state.wlColsOpen) {
        setWlColsOpen(false);
      } else if (state.groupingsOpen) {
        setGroupingsOpen(false);
      } else if (el("sidebar").classList.contains("open")) {
        closeSidebar();
      }
    });
    el("saveTokenRefreshBtn").addEventListener("click", () => {
      const tok = el("ghTokenInput").value.trim();
      if (!tok) {
        showRefreshModalMsg("Please paste a GitHub token with Actions: Read and write permission.", false);
        return;
      }
      localStorage.setItem(GH_TOKEN_KEY, tok);
      closeRefreshModal();
      triggerLiveSliceRefresh();
    });
    el("clearTokenBtn").addEventListener("click", () => {
      localStorage.removeItem(GH_TOKEN_KEY);
      el("ghTokenInput").value = "";
      showRefreshModalMsg("Saved token cleared from browser storage.", true);
    });
    el("reloadDataNowBtn").addEventListener("click", async () => {
      closeRefreshModal();
      try {
        await reloadDatasetFromServer();
      } catch (err) {
        const banner = el("errorBanner");
        banner.textContent = `Reload failed: ${err.message}`;
        banner.classList.remove("hidden");
      }
    });
  }

  let refreshInFlight = false;
  let lastDataEtag = "";
  let lastDataModified = "";
  let lastAutoCheckAt = 0;
  const AUTO_CHECK_INTERVAL_MS = 5 * 60 * 1000;

  function showRefreshModalMsg(msg, isInfo = false) {
    const box = el("refreshModalMsg");
    if (!msg) {
      box.classList.add("hidden");
      box.textContent = "";
      return;
    }
    box.textContent = msg;
    box.classList.toggle("info", isInfo);
    box.classList.remove("hidden");
  }

  function openRefreshModal(msg = "") {
    const saved = localStorage.getItem(GH_TOKEN_KEY) || "";
    el("ghTokenInput").value = saved;
    showRefreshModalMsg(msg, false);
    el("refreshModal").classList.remove("hidden");
    if (!saved) el("ghTokenInput").focus();
  }

  function closeRefreshModal() {
    el("refreshModal").classList.add("hidden");
  }

  function setRefreshBtnState(text, loading) {
    const btn = el("refreshBtn");
    btn.textContent = text;
    btn.disabled = loading;
    btn.classList.toggle("loading", loading);
  }

  async function reloadDatasetFromServer() {
    const resp = await fetch(`data/cds_data.json?t=${Date.now()}`, { cache: "no-store" });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    lastDataEtag = resp.headers.get("etag") || "";
    lastDataModified = resp.headers.get("last-modified") || "";
    const json = await resp.json();
    state.rawPrints = null;
    state.rawPrintsPromise = null;
    unpackDataset(json);
    renderActiveView();
    return json;
  }

  async function checkForServerDatasetUpdate() {
    if (document.hidden || refreshInFlight || !state.raw) return;
    lastAutoCheckAt = Date.now();
    try {
      const head = await fetch("data/cds_data.json", { method: "HEAD", cache: "no-store" });
      if (!head.ok) return;
      const etag = head.headers.get("etag") || "";
      const mod = head.headers.get("last-modified") || "";
      const hasHeaders = Boolean(etag || mod);
      if (hasHeaders && etag === lastDataEtag && mod === lastDataModified) {
        return;
      }
      const prevGen = state.raw?.meta?.generated_at || "";
      const resp = await fetch(`data/cds_data.json?t=${Date.now()}`, { cache: "no-store" });
      if (!resp.ok) return;
      const nextEtag = resp.headers.get("etag") || "";
      const nextMod = resp.headers.get("last-modified") || "";
      const json = await resp.json();
      lastDataEtag = nextEtag;
      lastDataModified = nextMod;
      if (json?.meta?.generated_at && json.meta.generated_at !== prevGen) {
        state.rawPrints = null;
        state.rawPrintsPromise = null;
        unpackDataset(json);
        renderActiveView();
      }
    } catch (_) {
      // Silently ignore transient network errors during background polling
    }
  }

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  async function triggerLiveSliceRefresh() {
    if (refreshInFlight) return;
    const token = localStorage.getItem(GH_TOKEN_KEY);
    if (!token) {
      openRefreshModal("");
      return;
    }

    refreshInFlight = true;
    el("errorBanner").classList.add("hidden");
    const prevGen = state.raw?.meta?.generated_at || "";
    const dispatchTime = Date.now();
    const headers = {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
    };

    try {
      setRefreshBtnState("⏳ Triggering…", true);
      const dispResp = await fetch(
        `https://api.github.com/repos/${GH_OWNER}/${GH_REPO}/actions/workflows/${GH_WORKFLOW}/dispatches`,
        {
          method: "POST",
          headers: { ...headers, "Content-Type": "application/json" },
          body: JSON.stringify({ ref: "main", inputs: { mode: "slices" } }),
        }
      );

      if (dispResp.status === 401 || dispResp.status === 403) {
        setRefreshBtnState("↻ Refresh Live", false);
        openRefreshModal("GitHub rejected the token (401/403). Ensure it has 'Actions: Read and write' on kawaskijt/DTCC_CDS.");
        return;
      }
      if (!dispResp.ok) {
        throw new Error(`Dispatch failed with HTTP ${dispResp.status}`);
      }

      let matchedRun = null;
      const deadline = dispatchTime + 240_000;
      while (Date.now() < deadline) {
        await sleep(5000);
        const elapsed = Math.round((Date.now() - dispatchTime) / 1000);
        const runsResp = await fetch(
          `https://api.github.com/repos/${GH_OWNER}/${GH_REPO}/actions/workflows/${GH_WORKFLOW}/runs?event=workflow_dispatch&per_page=5`,
          { headers, cache: "no-store" }
        );
        if (runsResp.ok) {
          const runsJson = await runsResp.json();
          const runs = runsJson.workflow_runs || [];
          matchedRun =
            runs.find((r) => Date.parse(r.created_at) >= dispatchTime - 15_000) ||
            matchedRun;
        }

        if (!matchedRun || matchedRun.status === "queued" || matchedRun.status === "waiting") {
          setRefreshBtnState(`⚙️ Queued (${elapsed}s)…`, true);
          continue;
        }
        if (matchedRun.status === "in_progress") {
          setRefreshBtnState(`⚙️ Pulling Slices (${elapsed}s)…`, true);
          continue;
        }
        if (matchedRun.status === "completed") {
          if (matchedRun.conclusion !== "success") {
            const banner = el("errorBanner");
            banner.innerHTML = `Live slice workflow finished with status "${escapeHtml(matchedRun.conclusion || "failed")}". <a href="${escapeHtml(matchedRun.html_url)}" target="_blank" rel="noopener noreferrer">View run logs ↗</a>`;
            banner.classList.remove("hidden");
            setRefreshBtnState("↻ Refresh Live", false);
            return;
          }
          break;
        }
      }

      if (!matchedRun || matchedRun.status !== "completed") {
        throw new Error("Timed out waiting for GitHub Actions workflow to finish.");
      }

      setRefreshBtnState("🚀 Updating UI…", true);
      let updated = false;
      for (let attempt = 0; attempt < 8; attempt++) {
        try {
          const fresh = await reloadDatasetFromServer();
          if (fresh?.meta?.generated_at && fresh.meta.generated_at !== prevGen) {
            updated = true;
            break;
          }
        } catch (_) {
          // Retry briefly while Pages CDN propagates
        }
        await sleep(4000);
      }

      setRefreshBtnState(updated ? "✅ Live Updated!" : "✅ Deployed (Reloading)", false);
      setTimeout(() => setRefreshBtnState("↻ Refresh Live", false), 4000);
    } catch (err) {
      const banner = el("errorBanner");
      banner.textContent = `Live refresh error: ${err.message}`;
      banner.classList.remove("hidden");
      setRefreshBtnState("↻ Refresh Live", false);
    } finally {
      refreshInFlight = false;
    }
  }

  async function init() {
    renderAllDbMultiDropdowns();
    updateDbFiltersSummary();
    syncWlMetricSegUi();
    syncDbMetricSegUi();
    setDbFiltersOpen(state.dbFiltersOpen);
    applyTheme(state.theme);
    applySidebarCollapsed(state.sidebarCollapsed);
    bindEvents();

    const initialHash = location.hash.replace("#", "");
    if (initialHash === "grid" || initialHash === "database") switchTab(initialHash, false);

    try {
      const resp = await fetch("data/cds_data.json", { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      lastDataEtag = resp.headers.get("etag") || "";
      lastDataModified = resp.headers.get("last-modified") || "";
      lastAutoCheckAt = Date.now();
      const json = await resp.json();
      unpackDataset(json);
      renderActiveView();
    } catch (err) {
      el("freshnessBadge").textContent = "Dataset unavailable";
      const banner = el("errorBanner");
      banner.textContent = `Could not load DTCC CDS dataset (data/cds_data.json): ${err.message}. Run scripts/build_data.py or trigger the GitHub Actions workflow.`;
      banner.classList.remove("hidden");
    }

    setInterval(checkForServerDatasetUpdate, AUTO_CHECK_INTERVAL_MS);
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && Date.now() - lastAutoCheckAt >= AUTO_CHECK_INTERVAL_MS) {
        checkForServerDatasetUpdate();
      }
    });
  }

  document.addEventListener("DOMContentLoaded", init);
})();
