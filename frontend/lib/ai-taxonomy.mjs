// Batch 3 AI taxonomy — UI mirror of backend/ai_taxonomy.py (canonical for
// the LLM prompt and server-side validation). Parity of slugs is asserted
// in frontend/tests/unit.test.mjs, tests/direct-turso-fixtures.test.mjs and
// backend/tests/test_ai_taxonomy.py.
export const AI_PRIMARY_CATEGORIES=[
  {slug:"business-economy",name:"Business & Economy"},
  {slug:"markets-finance",name:"Markets & Finance"},
  {slug:"technology",name:"Technology"},
  {slug:"india-national",name:"India / National"},
  {slug:"world-international",name:"World / International"},
  {slug:"politics-governance",name:"Politics & Governance"},
  {slug:"science",name:"Science"},
  {slug:"health",name:"Health"},
  {slug:"education-career",name:"Education & Career"},
  {slug:"sports",name:"Sports"},
  {slug:"entertainment",name:"Entertainment"},
  {slug:"lifestyle",name:"Lifestyle"},
  {slug:"environment-weather",name:"Environment & Weather"},
  {slug:"crime-law",name:"Crime & Law"},
];
export const AI_SUBCATEGORIES={
  "business-economy":[{slug:"corporate-earnings",name:"Corporate & Earnings"},{slug:"startups-funding",name:"Startups & Funding"},{slug:"trade-policy",name:"Trade & Policy"},{slug:"jobs-labour",name:"Jobs & Labour"},{slug:"real-estate-housing",name:"Real Estate & Housing"}],
  "markets-finance":[{slug:"stocks-markets",name:"Stocks & Markets"},{slug:"mutual-funds-sips",name:"Mutual Funds & SIPs"},{slug:"bonds-gsec",name:"Bonds & G-Sec"},{slug:"banking-rbi",name:"Banking & RBI"},{slug:"crypto-assets",name:"Crypto Assets"}],
  "technology":[{slug:"artificial-intelligence",name:"Artificial Intelligence"},{slug:"gadgets-devices",name:"Gadgets & Devices"},{slug:"cybersecurity",name:"Cybersecurity"},{slug:"internet-platforms",name:"Internet & Platforms"},{slug:"semiconductors-ev",name:"Semiconductors & EVs"}],
  "india-national":[{slug:"national-politics",name:"National Politics"},{slug:"state-politics",name:"State Politics"},{slug:"government-schemes",name:"Govt Schemes & Welfare"},{slug:"defence-security",name:"Defence & Security"},{slug:"agriculture-rural",name:"Agriculture & Rural"}],
  "world-international":[{slug:"united-states",name:"United States"},{slug:"europe-uk",name:"Europe & UK"},{slug:"china-asia",name:"China & Asia-Pacific"},{slug:"middle-east",name:"Middle East"},{slug:"war-diplomacy",name:"War & Diplomacy"}],
  "politics-governance":[{slug:"elections-voting",name:"Elections & Voting"},{slug:"courts-judiciary",name:"Courts & Judiciary"},{slug:"laws-regulation",name:"Laws & Regulation"},{slug:"corruption-accountability",name:"Corruption & Accountability"},{slug:"public-services",name:"Governance & Public Services"}],
  "science":[{slug:"space-exploration",name:"Space Exploration"},{slug:"scientific-research",name:"Research & Discovery"},{slug:"astronomy-physics",name:"Astronomy & Physics"},{slug:"biology-biotech",name:"Biology & Biotech"},{slug:"earth-climate-science",name:"Earth & Climate Science"}],
  "health":[{slug:"diseases-outbreaks",name:"Diseases & Outbreaks"},{slug:"mental-health-fitness",name:"Mental Health & Fitness"},{slug:"medicine-pharma",name:"Medicine & Pharma"},{slug:"healthcare-system",name:"Healthcare System"},{slug:"nutrition-wellness",name:"Nutrition & Wellness"}],
  "education-career":[{slug:"exams-admissions",name:"Exams & Admissions"},{slug:"higher-education",name:"Higher Education"},{slug:"careers-skills",name:"Careers & Skills"},{slug:"edtech-learning",name:"EdTech & Learning"},{slug:"student-life",name:"Student Life"}],
  "sports":[{slug:"cricket",name:"Cricket"},{slug:"football",name:"Football"},{slug:"olympics-multi-sport",name:"Olympics & Other Sports"},{slug:"sports-business",name:"Sports Business"},{slug:"athletes-stories",name:"Athletes & Stories"}],
  "entertainment":[{slug:"cinema-ott",name:"Cinema & OTT"},{slug:"music-celebrity",name:"Music & Celebrity"},{slug:"gaming-esports",name:"Gaming & Esports"},{slug:"television-streaming",name:"Television & Streaming"},{slug:"box-office-awards",name:"Box Office & Awards"}],
  "lifestyle":[{slug:"food-travel",name:"Food & Travel"},{slug:"fashion-beauty",name:"Fashion & Beauty"},{slug:"home-living",name:"Home & Living"},{slug:"relationships-family",name:"Relationships & Family"},{slug:"pets-animals",name:"Pets & Animals"}],
  "environment-weather":[{slug:"weather-disaster",name:"Weather & Disasters"},{slug:"climate-pollution",name:"Climate & Pollution"},{slug:"energy-transition",name:"Energy Transition"},{slug:"wildlife-nature",name:"Wildlife & Nature"},{slug:"water-resources",name:"Water Resources"}],
  "crime-law":[{slug:"crime-incidents",name:"Crime Incidents"},{slug:"cybercrime-fraud",name:"Cybercrime & Fraud"},{slug:"courts-trials",name:"Courts & Trials"},{slug:"policing-enforcement",name:"Policing & Enforcement"},{slug:"scams-corruption",name:"Scams & Corruption"}],
};
export const AI_SUBCATEGORY_PARENT={"corporate-earnings":"business-economy","startups-funding":"business-economy","trade-policy":"business-economy","jobs-labour":"business-economy","real-estate-housing":"business-economy","stocks-markets":"markets-finance","mutual-funds-sips":"markets-finance","bonds-gsec":"markets-finance","banking-rbi":"markets-finance","crypto-assets":"markets-finance","artificial-intelligence":"technology","gadgets-devices":"technology","cybersecurity":"technology","internet-platforms":"technology","semiconductors-ev":"technology","national-politics":"india-national","state-politics":"india-national","government-schemes":"india-national","defence-security":"india-national","agriculture-rural":"india-national","united-states":"world-international","europe-uk":"world-international","china-asia":"world-international","middle-east":"world-international","war-diplomacy":"world-international","elections-voting":"politics-governance","courts-judiciary":"politics-governance","laws-regulation":"politics-governance","corruption-accountability":"politics-governance","public-services":"politics-governance","space-exploration":"science","scientific-research":"science","astronomy-physics":"science","biology-biotech":"science","earth-climate-science":"science","diseases-outbreaks":"health","mental-health-fitness":"health","medicine-pharma":"health","healthcare-system":"health","nutrition-wellness":"health","exams-admissions":"education-career","higher-education":"education-career","careers-skills":"education-career","edtech-learning":"education-career","student-life":"education-career","cricket":"sports","football":"sports","olympics-multi-sport":"sports","sports-business":"sports","athletes-stories":"sports","cinema-ott":"entertainment","music-celebrity":"entertainment","gaming-esports":"entertainment","television-streaming":"entertainment","box-office-awards":"entertainment","food-travel":"lifestyle","fashion-beauty":"lifestyle","home-living":"lifestyle","relationships-family":"lifestyle","pets-animals":"lifestyle","weather-disaster":"environment-weather","climate-pollution":"environment-weather","energy-transition":"environment-weather","wildlife-nature":"environment-weather","water-resources":"environment-weather","crime-incidents":"crime-law","cybercrime-fraud":"crime-law","courts-trials":"crime-law","policing-enforcement":"crime-law","scams-corruption":"crime-law"};
export const AI_SUBCATEGORY_SLUGS=new Set(Object.keys(AI_SUBCATEGORY_PARENT));
export function subcategoriesFor(primarySlug){return AI_SUBCATEGORIES[primarySlug]||[]}
export function subcategoryName(slug){for(const subs of Object.values(AI_SUBCATEGORIES)){const hit=subs.find(s=>s.slug===slug);if(hit)return hit.name}return String(slug||"")}
