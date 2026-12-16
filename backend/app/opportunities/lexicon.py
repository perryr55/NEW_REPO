"""Small vocabularies for extraction: places and role words.

Skills are not listed here: postings are read with the same skill linker as
CVs (curated catalogue + ESCO), so a requirement and a candidate's skill land
on the same concept and can be compared in matching.
"""

CITIES = ["mumbai", "bengaluru", "bangalore", "delhi", "new delhi", "gurugram", "gurgaon", "noida", "hyderabad",
          "pune", "chennai", "kolkata", "ahmedabad", "kharagpur", "jaipur", "chandigarh", "kochi", "indore",
          "singapore", "london", "new york", "hong kong", "zurich", "dubai", "tokyo", "sydney"]
CITY_ALIASES = {"bangalore": "bengaluru", "gurgaon": "gurugram", "new delhi": "delhi"}

ROLE_WORDS = r"(?:intern(?:ship)?|analyst|engineer|researcher|associate|developer|scientist|fellow(?:ship)?|trainee|apprentice)"