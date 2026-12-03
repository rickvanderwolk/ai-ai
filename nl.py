"""
Dutch text for the server side: what the models are told, the names they
get, and the sentences shown when a conversation ends. The pages in web/
carry their own Dutch text.

To run the conversations in another language, copy this file (for example
to en.py), translate the values, and change `import nl as lang` in
conversation.py and server.py.
"""

import re

LANGUAGE = "nl-NL"

# The whole system prompt. {goal} is the visitor's instruction as a sentence,
# see goal_sentence() in conversation.py. Without "korte berichten" models
# write walls of text that run into MAX_WORDS.
FRAME = ("Je heet {name}. Je chat met {other}, in het Nederlands, in korte "
         "berichten. {goal}")

# The first message for whoever starts.
START = "(Jij begint.)"

# Shown on the screen when a conversation stops, per stop code.
END_REASONS = {
    "max turns": "klaar",
    "walked out": "{who} heeft het gesprek verlaten",
    "time up": "de tijd is om",
    "loop": "ze praten in een kringetje",
    "stuck": "{who} wist niets meer te zeggen",
    "made room": "maakt plaats voor een nieuw gesprek",
    "skipped": "overgeslagen",
    "error": "er ging iets mis met het model",
}

# Why a turn was rejected or counted as repetition (shown in the archive).
EMPTY = "niets gezegd"
REPEAT_LITERAL = "letterlijk overgenomen"
REPEAT_SIMILAR = "te veel als eerder"
REPEAT_NO_NEW = "geen nieuwe woorden"

# An action in which someone leaves: *loopt weg*, *stapt de deur uit*. Ends
# the conversation and is removed from the message.
WALK_OUT = re.compile(
    r"\*[^*]*\b(loopt|stapt|rent|beent|gaat|vlucht|vertrekt)\s+(\w+\s+){0,2}"
    r"(weg|naar buiten|de deur uit|ervandoor|vandoor)\b[^*]*\*"
    r"|\*\s*(vertrekt|vlucht)\s*\*", re.I)

# Words that do not count when checking for repetition.
STOPWORDS = {
    "de", "het", "een", "en", "of", "maar", "want", "dus", "als", "dan", "die",
    "dat", "deze", "dit", "er", "zijn", "was", "ben", "bent", "heb", "hebt",
    "heeft", "had", "wordt", "worden", "werd", "ik", "jij", "je", "u", "hij",
    "zij", "ze", "we", "wij", "mij", "mijn", "jouw", "uw", "zich", "te", "in",
    "op", "aan", "van", "voor", "met", "bij", "om", "naar", "uit", "over",
    "door", "tot", "niet", "geen", "ook", "nog", "al", "wel", "meer", "zo",
    "hier", "daar", "wat", "hoe", "waar", "wie", "kan", "kun", "kunt", "zal",
    "zou", "moet", "wil", "gaan", "gaat", "ga", "laat", "laten",
}

# Each conversation gets two different names from this list.
NAMES = [
    "Sanne", "Bram", "Noor", "Daan", "Fenna", "Joep", "Mila", "Ties", "Yara", "Sem",
    "Lotte", "Ravi", "Isa", "Jip", "Fleur", "Wout", "Robin", "Kim", "Lou", "Max",
    "Anouk", "Bas", "Céline", "Dirk", "Esmee", "Freek", "Gijs", "Hanna", "Ilse", "Jesse",
    "Kees", "Liam", "Maud", "Nina", "Olaf", "Pien", "Quinten", "Roos", "Stijn", "Tess",
    "Ugo", "Vera", "Wessel", "Xander", "Yusuf", "Zoë", "Ayla", "Bo", "Chantal", "Dewi",
    "Elif", "Floor", "Gerrit", "Hidde", "Ivo", "Jolien", "Karim", "Lisa", "Mees", "Naima",
    "Otto", "Puck", "Rutger", "Saar", "Teun", "Uma", "Vince", "Wilma", "Yvonne", "Zeger",
    "Annie", "Bertus", "Cor", "Dineke", "Ed", "Femke", "Gerda", "Henk", "Ingrid", "Jan",
    "Kevin", "Lieke", "Marco", "Nadia", "Priya", "Rik", "Senna", "Thijs", "Veerle", "Zara",
]

# Names used on the "how does this work" page to show a prompt.
EXAMPLE = (("Sanne", "Bram", "Je wilt weg"), ("Bram", "Sanne", "Je bent een lepel"))

# How smart a model is, by size in billions of parameters. A fixed scale of
# what exists, not of what runs here: each step is x10. Same order as BRAINS
# in web/common.js.
BRAINS = ((1, "mini brein"), (10, "klein brein"), (100, "middel brein"),
          (1000, "groot brein"), (float("inf"), "reuzenbrein"))
UNKNOWN_BRAIN = "onbekend brein"

# Lines for --fake, to test the pages without ollama. {goal} is the goal.
FAKE = ["Nou, daar zeg je wat.", "Hoe bedoel je precies?", "Ik weet het niet, hoor.",
        "Dat had ik niet verwacht.", "Zullen we het daar later over hebben?",
        "Eerlijk gezegd denk ik daar anders over.", "Ja, precies, dat bedoel ik.",
        "Wacht even, ik moet even nadenken.", "Grappig dat je dat zegt.",
        "Weet je, {goal}.", "Even serieus: {goal}."]

# Error messages for the phone.
ERRORS = {
    "no_favourite": "Die favoriet bestaat niet meer.",
    "no_goal": "Geef ze allebei een opdracht.",
    "already_queued": "Je hebt al een gesprek in de wachtrij.",
    "queue_full": "De wachtrij is vol. Probeer het zo nog eens.",
    "not_found": "Niet gevonden.",
    "conversation_not_found": "Gesprek niet gevonden.",
    "unknown_action": "Onbekende actie.",
    "wrong_key": "Verkeerde sleutel.",
}
