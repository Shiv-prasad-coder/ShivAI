"""Checks that ShivAI understands the ways people ask for pictures.

Run:  python test_picture_requests.py
"""

from model.picture_requests import bare_request, is_more_request, parse

# sentence -> expected topic  (optionally (topic, count) or (topic, count, generate))
PICTURE_REQUESTS = {
    # --- noun first --------------------------------------------------------
    "photos of the taj mahal": "taj mahal",
    "pictures of red pandas": "red pandas",
    "pics of tigers": "tigers",
    "images of the eiffel tower": "eiffel tower",
    "photographs of mount everest": "mount everest",
    "wallpapers of mountains": "mountains",
    "hd wallpapers of nature": "nature",
    "4k images of the moon": "moon",
    "high quality photos of golden retrievers": "golden retrievers",
    "beautiful pictures of kerala": "kerala",
    "a picture of a cat": ("cat", 3),
    "a photo of the golden gate bridge": ("golden gate bridge", 3),
    "an image of saturn": ("saturn", 3),
    "some photos of paris": "paris",
    "a few pictures of lions": "lions",
    "pictures showing the northern lights": "northern lights",
    "illustrations of dinosaurs": "dinosaurs",
    "paintings of van gogh": "van gogh",
    "drawings of birds": "birds",
    "gifs of dancing cats": "dancing cats",
    "stock photos of offices": "offices",
    "clipart of apples": "apples",
    "photos related to space": "space",
    # --- verb + noun ------------------------------------------------------
    "show me pictures of the taj mahal": "taj mahal",
    "show pictures of elephants": "elephants",
    "find photos of bengaluru": "bengaluru",
    "find me images of sunflowers": "sunflowers",
    "get me pics of ferraris": "ferraris",
    "give me photos of the great wall of china": "great wall of china",
    "gimme pics of puppies": "puppies",
    "display images of the solar system": "solar system",
    "search for images of the colosseum": "colosseum",
    "search images of rainbows": "rainbows",
    "send me photos of the beach": "beach",
    "fetch pictures of hummingbirds": "hummingbirds",
    "pull up images of the mona lisa": "mona lisa",
    "bring up photos of tokyo": "tokyo",
    "look up pictures of koalas": "koalas",
    "share some photos of goa": "goa",
    "grab me some images of pandas": "pandas",
    "load pictures of snow leopards": "snow leopards",
    # --- topic first ------------------------------------------------------
    "taj mahal photos": "taj mahal",
    "show me taj mahal photos": "taj mahal",
    "red panda pictures": "red panda",
    "cute cat pics": "cute cat",
    "eiffel tower images please": "eiffel tower",
    "mountain wallpapers": "mountain",
    "nature wallpaper hd": "nature",
    "show me some cute cat pictures": "cute cat",
    "find tiger photos": "tiger",
    "bmw car images": "bmw car",
    "virat kohli photos": "virat kohli",
    "show me 3 dog photos": ("dog", 3),
    "sunset hd images": "sunset",
    "lion photo gallery": "lion",
    "space pictures pls": "space",
    "ocean photos plz": "ocean",
    "galaxy images from the internet": "galaxy",
    # --- bare noun --------------------------------------------------------
    "photos: mount everest": "mount everest",
    "image taj mahal": "taj mahal",
    "pictures - northern lights": "northern lights",
    "pics red panda": "red panda",
    # --- polite / asking --------------------------------------------------
    "can you show me pictures of the taj mahal": "taj mahal",
    "could you find photos of paris": "paris",
    "please show me images of tigers": "tigers",
    "can u send pics of puppies": "puppies",
    "would you show me some photos of rome": "rome",
    "can you show me tiger photos": "tiger",
    "hey shivai, show me pictures of mars": "mars",
    "please can you find me photos of the himalayas": "himalayas",
    "do you have pictures of the moon": "moon",
    "do you have any photos of london": "london",
    "have you got any images of whales": "whales",
    "got any pics of kittens": "kittens",
    "is there a picture of the burj khalifa": ("burj khalifa", 3),
    "are there any photos of antarctica": "antarctica",
    "any photos of the grand canyon": "grand canyon",
    "can i see pictures of the pyramids": "pyramids",
    "may i see some photos of venice": "venice",
    "is it possible to show me pictures of jupiter": "jupiter",
    # --- wanting to see ----------------------------------------------------
    "i want to see pictures of the ocean": "ocean",
    "i want pictures of the alps": "alps",
    "i need images of solar panels": "solar panels",
    "i'd like to see photos of iceland": "iceland",
    "i would like some pictures of horses": "horses",
    "i wanna see pics of sharks": "sharks",
    "let me see photos of the taj mahal": "taj mahal",
    "lemme see some cat pics": "cat",
    "show me the eiffel tower": "eiffel tower",
    "show me a red panda": "red panda",
    "i want to see a blue whale": "blue whale",
    "can i see the northern lights": "northern lights",
    # --- appearance ---------------------------------------------------------
    "what does a red panda look like": "red panda",
    "what does the taj mahal look like": "taj mahal",
    "what do koalas look like": "koalas",
    "how does mars look": "mars",
    "how do pandas look": "pandas",
    "show me what a platypus looks like": "platypus",
    "what did dinosaurs look like": "dinosaurs",
    # --- quantity -----------------------------------------------------------
    "show me 3 photos of the taj mahal": ("taj mahal", 3),
    "give me five pictures of cats": ("cats", 5),
    "10 images of sunsets": ("sunsets", 10),
    "show me 2 pics of lamborghinis": ("lamborghinis", 2),
    "show me 50 photos of dogs": ("dogs", 12),          # capped
    "one picture of a sunflower": ("sunflower", 1),
    # --- search engines -----------------------------------------------------
    "google taj mahal images": "taj mahal",
    "google images of the moon": "moon",
    "image search red panda": "red panda",
    "photo search for golden temple": "golden temple",
    # --- generation (answered with real photos + a note) ---------------------
    "draw a cat": ("cat", 6, True),
    "draw me a dragon": ("dragon", 6, True),
    "generate an image of a castle": ("castle", 6, True),
    "create a picture of a sunset": ("sunset", 6, True),
    "make an image of a robot": ("robot", 6, True),
    "paint a mountain landscape": ("mountain landscape", 6, True),
    "sketch a horse": ("horse", 6, True),
    "can you generate images of futuristic cities": ("futuristic cities", 6, True),
    # --- typos and slang -----------------------------------------------------
    "show me picutres of the taj mahal": "taj mahal",
    "pictues of cats": "cats",
    "phots of dogs": "dogs",
    "imges of mars": "mars",
    "fotos of barcelona": "barcelona",
    "pix of new york": "new york",
    "imgs of lions": "lions",
    "show me photoes of delhi": "delhi",
    # --- Hinglish -------------------------------------------------------------
    "taj mahal ki photo dikhao": "taj mahal",
    "taj mahal ki photos": "taj mahal",
    "sher ki photo dikhao": "sher",
    "virat kohli ka photo bhejo": "virat kohli",
    "photo dikhao taj mahal": "taj mahal",
    "goa ke photos dikhao": "goa",
    # --- punctuation / casing ---------------------------------------------------
    "Show me photos of the Taj Mahal!": "taj mahal",
    "PICTURES OF CATS": "cats",
    "photos of \"red pandas\"": "red pandas",
    "taj mahal photos?": "taj mahal",
}

NOT_PICTURE_REQUESTS = [
    # questions about images in general
    "what is an image", "what is a jpeg image", "how do i resize images",
    "what are pixels in images", "image processing in python", "convert image to pdf",
    "how to take good photos", "best camera for photos", "how many photos can i store",
    "what is photography", "who invented the camera", "what is photosynthesis",
    "pictures are worth a thousand words", "photos app not working", "image size",
    # the user's own files
    "compress my photos", "resize these images", "what colors are in this image",
    "how big is the picture", "describe the uploaded image", "is this photo bright",
    "summarize the uploaded pdf",
    # "show me" that isn't about pictures
    "show me how to sort a list", "show me the code", "show me an example of recursion",
    "show me the difference between list and tuple", "show me a joke",
    "show me the weather in london", "show me the time",
    # other look-alikes
    "what does recursion mean", "how does a computer work", "how does it look",
    "what do you think", "i want to learn python", "i want to see the weather in paris",
    "i love taking pictures", "make a list of fruits", "create a table in sql",
    "draw a graph in matplotlib", "design a database schema", "who is the president",
    "tell me more", "hi", "thanks", "what is 25*4", "define picture",
    "can you help me", "do you have feelings", "is there a god",
]

# Picture requests without a topic: use the conversation's current topic
BARE_REQUESTS = {
    "show pictures also": 6, "show me pictures": 6, "show pictures": 6, "pictures": 6,
    "pics?": 6, "any pics": 6, "any photos?": 6, "photos please": 6, "pics pls": 6,
    "show photos of it": 6, "show me photos of him too": 6, "pictures of them": 6,
    "can you show me some pictures": 6, "also show pictures": 6, "and photos": 6,
    "show me 3 photos": 3, "give me two pictures": 2, "i want to see pictures": 6,
    "do you have pictures of it": 6, "send pics": 6, "images too": 6, "photos as well": 6,
    "show me some hd wallpapers": 6, "ok show photos": 6,
}
NOT_BARE_REQUESTS = ["show me pictures of the taj mahal", "taj mahal photos", "what is a picture",
                     "compress my photos", "how do i take pictures", "show me the code",
                     "pictures are nice", "tell me more", "more photos"]

MORE_REQUESTS = ["more photos", "show me more pictures", "more pics please", "another photo",
                 "different images", "next images", "give me 5 more photos", "more ones",
                 "load more", "next page", "show more pictures", "send me more pics"]
NOT_MORE_REQUESTS = ["tell me more", "more", "what is more", "more about tigers", "photos of more"]


def main():
    failures = 0

    for sentence, expected in PICTURE_REQUESTS.items():
        topic, count, generate = (expected, None, False) if isinstance(expected, str) else (
            *expected, *([False] if len(expected) == 2 else []))
        result = parse(sentence)
        ok = (result is not None and result.topic == topic
              and (count is None or result.count == count) and result.generate == generate)
        if not ok:
            failures += 1
            print(f"FAIL picture  {sentence!r}: got {result}, want topic={topic!r} count={count} generate={generate}")

    for sentence in NOT_PICTURE_REQUESTS:
        result = parse(sentence)
        if result is not None:
            failures += 1
            print(f"FAIL not-pic  {sentence!r}: got {result}")

    for sentence, count in BARE_REQUESTS.items():
        got = bare_request(sentence)
        if got != count:
            failures += 1
            print(f"FAIL bare     {sentence!r}: got {got}, want {count}")
        if parse(sentence) is not None:
            failures += 1
            print(f"FAIL bare-parse {sentence!r}: parse() found topic {parse(sentence).topic!r}")

    for sentence in NOT_BARE_REQUESTS:
        if bare_request(sentence) is not None:
            failures += 1
            print(f"FAIL not-bare {sentence!r}")

    for sentence in MORE_REQUESTS:
        if not is_more_request(sentence):
            failures += 1
            print(f"FAIL more     {sentence!r}")

    for sentence in NOT_MORE_REQUESTS:
        if is_more_request(sentence):
            failures += 1
            print(f"FAIL not-more {sentence!r}")

    total = (len(PICTURE_REQUESTS) + len(NOT_PICTURE_REQUESTS) + len(MORE_REQUESTS)
             + len(NOT_MORE_REQUESTS) + 2 * len(BARE_REQUESTS) + len(NOT_BARE_REQUESTS))
    print(f"\n{total - failures}/{total} passed")
    return failures


if __name__ == "__main__":
    raise SystemExit(1 if main() else 0)
