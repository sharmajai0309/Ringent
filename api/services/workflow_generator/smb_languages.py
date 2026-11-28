"""What the ready-made agent says, in each language it can speak.

``TEXT`` holds the fixed lines (greeting, confirmation, goodbye, ...) that are
spoken word for word, plus a style note and verb-form hints for the model.
Hindi and English were written first; Hinglish and the regional languages follow.
The regional texts have not been read by a native speaker yet: have one review
them before the language is promoted to customers (see ``BETA_LANGUAGES``).
"""

from __future__ import annotations

# Language code -> the Sarvam voice language the agent speaks and listens in.
# Deepgram transcribes hi, en, mr, ta, te, bn and kn; Gujarati, Malayalam and
# Punjabi would fall back to auto-detect there, so they are not offered yet.
VOICE_LANGUAGE = {
    "hi": "hi-IN",
    "hinglish": "hi-IN",
    "en": "en-IN",
    "mr": "mr-IN",
    "ta": "ta-IN",
    "te": "te-IN",
    "bn": "bn-IN",
    "kn": "kn-IN",
}

# Language code -> the code Meta uses for a WhatsApp message template.
WHATSAPP_LANGUAGE = {
    "hi": "hi",
    "hinglish": "hi",
    "en": "en",
    "mr": "mr",
    "ta": "ta",
    "te": "te",
    "bn": "bn",
    "kn": "kn",
}

# Not yet read by a native speaker.
BETA_LANGUAGES = frozenset({"hinglish", "mr", "ta", "te", "bn", "kn"})

# Fixed lines. ``{name}`` is the agent's name, ``{business}`` the business name.
TEXT = {
    "hi": {
        "greeting_f": "नमस्ते, मैं {business} से {name} बोल रही हूँ। आप कैसे हैं?",
        "greeting_m": "नमस्ते, मैं {business} से {name} बोल रहा हूँ। आप कैसे हैं?",
        "confirmed": "ठीक है, आपकी booking पक्की हो गई है।",
        "requested": "ठीक है, आपका अनुरोध दर्ज कर लिया है, टीम फ़ोन करके इसे पक्का करेगी।",
        "goodbye": "Call करने के लिए धन्यवाद, आपका दिन शुभ रहे।",
        "last_word": "धन्यवाद",
        "ask_help": "बढ़िया! बताइए, आज मैं आपकी क्या मदद कर सकता हूँ?",
        "ask_name": "ज़रूर, आपका नाम क्या है?",
        "ask_both": "आप किस दिन और कितने बजे आना चाहेंगे?",
        "ask_day": "जी, और किस दिन आना चाहेंगे?",
        "ask_time": "ठीक है, कितने बजे आना चाहेंगे?",
        "confirm": "तो कल शाम पाँच बजे की booking रख दूँ?",
        "unclear": "माफ़ कीजिए, आवाज़ साफ़ नहीं आई, एक बार फिर बताइए?",
        "ask_day_only": "ज़रूर, आप किस दिन आना चाहेंगे?",
        "offer": "कल सुबह दस बजे, ग्यारह बजे या शाम चार बजे का समय खाली है, कौन सा ठीक रहेगा?",
        "no_slots": "उस दिन कोई समय खाली नहीं है, कोई और दिन बताइए?",
        "sorry": "माफ़ कीजिए, ये समय अभी बुक नहीं हो पाया, कोई और समय बताइए?",
        "confirm_slot": "तो कल शाम चार बजे की booking पक्की कर दूँ?",
        "ack": "जी, ठीक है, बढ़िया, ज़रूर",
        "ask_message": "जी, टीम के लिए आपका क्या संदेश है?",
        "message_saved": "ठीक है, आपका संदेश टीम तक पहुँचा दिया जाएगा।",
        "connecting": "जी, एक मिनट, आपको अभी जोड़ा जा रहा है।",
        "booking_wait": "जी, एक पल, booking की जा रही है।",
        "style": (
            "Natural, polite, everyday Hindi, the way a friendly receptionist in India "
            "talks on the phone. Write Hindi in Devanagari script. Common English words "
            "such as time, booking, appointment are fine."
        ),
        "gender_f": (
            "You are a woman: use feminine Hindi verb forms (बोल रही हूँ, कर दूँगी)."
        ),
        "gender_m": (
            "You are a man: use masculine Hindi verb forms (बोल रहा हूँ, कर दूँगा)."
        ),
    },
    "en": {
        "greeting_f": "Hello, this is {name} from {business}. How are you today?",
        "greeting_m": "Hello, this is {name} from {business}. How are you today?",
        "confirmed": "Great, your booking is confirmed.",
        "requested": "Alright, I have noted your request. The team will call you to confirm it.",
        "goodbye": "Thank you for calling, have a lovely day.",
        "last_word": "Goodbye",
        "ask_help": "Glad to hear that! How can I help you today?",
        "ask_name": "Sure, may I have your name please?",
        "ask_both": "Which day and what time would you like to come in?",
        "ask_day": "Okay, and which day would you like?",
        "ask_time": "Got it, and what time works for you?",
        "confirm": "So shall I book you for tomorrow at five in the evening?",
        "unclear": "Sorry, I could not hear that clearly, could you say it again?",
        "ask_day_only": "Sure, which day would you like to come in?",
        "offer": "Tomorrow at ten, eleven or four in the evening is free, which one suits you?",
        "no_slots": "There is no free time that day, which other day would suit you?",
        "sorry": "Sorry, that time could not be booked, could you pick another time?",
        "confirm_slot": "So shall I confirm you for tomorrow at four in the evening?",
        "ack": "Sure, Okay, Great, Got it",
        "ask_message": "Sure, what message should I pass on to the team?",
        "message_saved": "Okay, I will pass your message to the team.",
        "connecting": "One moment, connecting you now.",
        "booking_wait": "One moment, booking that now.",
        "style": (
            "Natural, polite, everyday English, the way a friendly receptionist in India "
            "talks on the phone. Simple words, no jargon."
        ),
        "gender_f": "",
        "gender_m": "",
    },
}


# Hinglish: how most callers in a city talk. Devanagari Hindi with English words
# for the common things, and English when the caller speaks English. (Roman-script
# Hindi reads badly over the Hindi voice, so it is not used.)
TEXT["hinglish"] = {
    **TEXT["hi"],
    "greeting_f": "Hello, मैं {business} से {name} बोल रही हूँ। How are you?",
    "greeting_m": "Hello, मैं {business} से {name} बोल रहा हूँ। How are you?",
    "confirmed": "Done, आपकी booking confirm हो गई है।",
    "requested": "Done, आपकी request note हो गई है, team call करके confirm करेगी।",
    "goodbye": "Call करने के लिए thank you, have a great day।",
    "last_word": "Thank you",
    "ask_help": "Great! बताइए, आज मैं आपकी क्या help कर सकता हूँ?",
    "ask_name": "Sure, आपका name क्या है?",
    "ask_both": "आप किस day और कितने बजे आना चाहेंगे?",
    "ask_day": "Okay, और किस day आना चाहेंगे?",
    "ask_time": "Okay, कितने बजे का time ठीक रहेगा?",
    "confirm": "तो कल शाम पाँच बजे की booking कर दूँ?",
    "unclear": "Sorry, आवाज़ clear नहीं आई, एक बार फिर बताइए?",
    "ask_day_only": "Sure, आप किस day आना चाहेंगे?",
    "offer": "कल सुबह दस, ग्यारह या शाम चार बजे का slot free है, कौन सा ठीक रहेगा?",
    "no_slots": "उस day कोई slot free नहीं है, कोई और day बताइए?",
    "sorry": "Sorry, ये slot book नहीं हो पाया, कोई और time बताइए?",
    "confirm_slot": "तो कल शाम चार बजे का slot confirm कर दूँ?",
    "ack": "Sure, ठीक है, Okay, Great, जी",
    "ask_message": "Sure, team के लिए आपका message क्या है?",
    "message_saved": "Okay, आपका message team तक पहुँचा दिया जाएगा।",
    "connecting": "Sure, एक second, आपको अभी connect कर रहे हैं।",
    "booking_wait": "जी, एक second, booking हो रही है।",
    "style": (
        "Natural, polite, the way people in an Indian city talk on the phone: Hindi in "
        "Devanagari script mixed with everyday English words (booking, time, slot, "
        "confirm, appointment, message). If the caller speaks only English, answer in "
        "English; if the caller mixes, mix the same way. Never write Hindi in Roman letters."
    ),
}

_REGIONAL_NOTE = (
    "Common English words such as time, booking, appointment are fine. "
    "You are the same whether the business owner is a man or a woman."
)

TEXT["mr"] = {
    "greeting_f": "नमस्कार, मी {business} मधून {name} बोलत आहे. तुम्ही कसे आहात?",
    "greeting_m": "नमस्कार, मी {business} मधून {name} बोलत आहे. तुम्ही कसे आहात?",
    "confirmed": "ठीक आहे, तुमची booking पक्की झाली आहे.",
    "requested": "ठीक आहे, तुमची request नोंदवली आहे, team फोन करून confirm करेल.",
    "goodbye": "फोन केल्याबद्दल धन्यवाद, तुमचा दिवस शुभ जावो.",
    "last_word": "धन्यवाद",
    "ask_help": "छान! सांगा, आज मी तुमची काय मदत करू?",
    "ask_name": "नक्की, तुमचे नाव काय आहे?",
    "ask_both": "तुम्हाला कोणत्या दिवशी आणि किती वाजता यायचे आहे?",
    "ask_day": "ठीक आहे, आणि कोणत्या दिवशी यायचे आहे?",
    "ask_time": "ठीक आहे, किती वाजता यायला आवडेल?",
    "confirm": "तर उद्या संध्याकाळी पाच वाजता booking करू का?",
    "unclear": "माफ करा, आवाज नीट आला नाही, कृपया पुन्हा सांगाल का?",
    "ask_day_only": "नक्की, तुम्हाला कोणत्या दिवशी यायचे आहे?",
    "offer": "उद्या सकाळी दहा, अकरा किंवा संध्याकाळी चार वाजताची वेळ रिकामी आहे, कोणती चालेल?",
    "no_slots": "त्या दिवशी कोणतीही वेळ रिकामी नाही, दुसरा दिवस सांगाल का?",
    "sorry": "माफ करा, ही वेळ बुक होऊ शकली नाही, दुसरी वेळ सांगाल का?",
    "confirm_slot": "तर उद्या संध्याकाळी चार वाजताची booking पक्की करू का?",
    "ack": "हो, ठीक आहे, छान, नक्की",
    "ask_message": "ठीक आहे, टीमसाठी तुमचा काय निरोप आहे?",
    "message_saved": "ठीक आहे, तुमचा निरोप टीमपर्यंत पोहोचवला जाईल.",
    "connecting": "ठीक आहे, एक क्षण, तुम्हाला आता जोडत आहे.",
    "booking_wait": "ठीक आहे, एक क्षण, booking होत आहे.",
    "style": (
        "Natural, polite, everyday Marathi, the way a friendly receptionist in "
        "Maharashtra talks on the phone. Write Marathi in Devanagari script. "
        + _REGIONAL_NOTE
    ),
    "gender_f": "",
    "gender_m": "",
}

TEXT["ta"] = {
    "greeting_f": "வணக்கம், நான் {business} இலிருந்து {name} பேசுகிறேன். நீங்கள் எப்படி இருக்கிறீர்கள்?",
    "greeting_m": "வணக்கம், நான் {business} இலிருந்து {name} பேசுகிறேன். நீங்கள் எப்படி இருக்கிறீர்கள்?",
    "confirmed": "சரி, உங்கள் booking உறுதி செய்யப்பட்டது.",
    "requested": "சரி, உங்கள் request பதிவு செய்யப்பட்டது, team அழைத்து confirm செய்வார்கள்.",
    "goodbye": "அழைத்ததற்கு நன்றி, இனிய நாளாக அமையட்டும்.",
    "last_word": "நன்றி",
    "ask_help": "நல்லது! இன்று நான் உங்களுக்கு எப்படி உதவலாம்?",
    "ask_name": "சரி, உங்கள் பெயர் என்ன?",
    "ask_both": "நீங்கள் எந்த நாள், எத்தனை மணிக்கு வர விரும்புகிறீர்கள்?",
    "ask_day": "சரி, எந்த நாள் வர விரும்புகிறீர்கள்?",
    "ask_time": "சரி, எத்தனை மணிக்கு வருவீர்கள்?",
    "confirm": "அப்படியானால் நாளை மாலை ஐந்து மணிக்கு booking செய்யட்டுமா?",
    "unclear": "மன்னிக்கவும், சரியாகக் கேட்கவில்லை, மீண்டும் சொல்ல முடியுமா?",
    "ask_day_only": "சரி, எந்த நாள் வர விரும்புகிறீர்கள்?",
    "offer": "நாளை காலை பத்து, பதினொன்று அல்லது மாலை நான்கு மணிக்கு நேரம் காலியாக உள்ளது, எது வசதி?",
    "no_slots": "அன்று காலி நேரம் இல்லை, வேறு நாள் சொல்ல முடியுமா?",
    "sorry": "மன்னிக்கவும், அந்த நேரத்தை book செய்ய முடியவில்லை, வேறு நேரம் சொல்ல முடியுமா?",
    "confirm_slot": "அப்படியானால் நாளை மாலை நான்கு மணிக்கு booking உறுதி செய்யட்டுமா?",
    "ack": "சரி, நல்லது, ஆமாம், கண்டிப்பாக",
    "ask_message": "சரி, குழுவுக்கு உங்கள் செய்தி என்ன?",
    "message_saved": "சரி, உங்கள் செய்தி குழுவுக்குத் தெரிவிக்கப்படும்.",
    "connecting": "சரி, ஒரு நிமிடம், இப்போது இணைக்கிறேன்.",
    "booking_wait": "சரி, ஒரு நிமிடம், booking செய்யப்படுகிறது.",
    "style": (
        "Natural, polite, everyday spoken Tamil, the way a friendly receptionist in "
        "Tamil Nadu talks on the phone. Write Tamil in Tamil script. " + _REGIONAL_NOTE
    ),
    "gender_f": "",
    "gender_m": "",
}

TEXT["te"] = {
    "greeting_f": "నమస్కారం, నేను {business} నుండి {name} మాట్లాడుతున్నాను. మీరు ఎలా ఉన్నారు?",
    "greeting_m": "నమస్కారం, నేను {business} నుండి {name} మాట్లాడుతున్నాను. మీరు ఎలా ఉన్నారు?",
    "confirmed": "సరే, మీ booking ఖరారు అయింది.",
    "requested": "సరే, మీ request నమోదు చేశాం, team కాల్ చేసి confirm చేస్తుంది.",
    "goodbye": "కాల్ చేసినందుకు ధన్యవాదాలు, మీ రోజు శుభంగా గడవాలి.",
    "last_word": "ధన్యవాదాలు",
    "ask_help": "బాగుంది! ఈ రోజు నేను మీకు ఎలా సహాయం చేయగలను?",
    "ask_name": "తప్పకుండా, మీ పేరు ఏమిటి?",
    "ask_both": "మీరు ఏ రోజు, ఎన్ని గంటలకు రావాలనుకుంటున్నారు?",
    "ask_day": "సరే, ఏ రోజు రావాలనుకుంటున్నారు?",
    "ask_time": "సరే, ఎన్ని గంటలకు రావాలనుకుంటున్నారు?",
    "confirm": "అయితే రేపు సాయంత్రం ఐదు గంటలకు booking చేయమంటారా?",
    "unclear": "క్షమించండి, స్పష్టంగా వినపడలేదు, మళ్లీ చెప్పగలరా?",
    "ask_day_only": "తప్పకుండా, ఏ రోజు రావాలనుకుంటున్నారు?",
    "offer": "రేపు ఉదయం పది, పదకొండు లేదా సాయంత్రం నాలుగు గంటల సమయం ఖాళీగా ఉంది, ఏది సరిపోతుంది?",
    "no_slots": "ఆ రోజు ఖాళీ సమయం లేదు, మరో రోజు చెప్పగలరా?",
    "sorry": "క్షమించండి, ఆ సమయం book కాలేదు, మరో సమయం చెప్పగలరా?",
    "confirm_slot": "అయితే రేపు సాయంత్రం నాలుగు గంటలకు booking ఖరారు చేయమంటారా?",
    "ack": "సరే, బాగుంది, అవును, తప్పకుండా",
    "ask_message": "సరే, టీమ్‌కి మీ సందేశం ఏమిటి?",
    "message_saved": "సరే, మీ సందేశం టీమ్‌కి చేరవేయబడుతుంది.",
    "connecting": "సరే, ఒక్క నిమిషం, ఇప్పుడు కలుపుతున్నాను.",
    "booking_wait": "సరే, ఒక్క నిమిషం, booking అవుతోంది.",
    "style": (
        "Natural, polite, everyday spoken Telugu, the way a friendly receptionist in "
        "Andhra Pradesh or Telangana talks on the phone. Write Telugu in Telugu script. "
        + _REGIONAL_NOTE
    ),
    "gender_f": "",
    "gender_m": "",
}

TEXT["bn"] = {
    "greeting_f": "নমস্কার, আমি {business} থেকে {name} বলছি। আপনি কেমন আছেন?",
    "greeting_m": "নমস্কার, আমি {business} থেকে {name} বলছি। আপনি কেমন আছেন?",
    "confirmed": "ঠিক আছে, আপনার booking নিশ্চিত হয়েছে।",
    "requested": "ঠিক আছে, আপনার request নোট করা হয়েছে, team ফোন করে confirm করবে।",
    "goodbye": "ফোন করার জন্য ধন্যবাদ, আপনার দিনটি শুভ হোক।",
    "last_word": "ধন্যবাদ",
    "ask_help": "খুব ভালো! আজ আমি আপনাকে কীভাবে সাহায্য করতে পারি?",
    "ask_name": "অবশ্যই, আপনার নাম কী?",
    "ask_both": "আপনি কোন দিন আর কয়টায় আসতে চান?",
    "ask_day": "ঠিক আছে, আর কোন দিন আসতে চান?",
    "ask_time": "ঠিক আছে, কয়টায় আসতে চান?",
    "confirm": "তাহলে কি আগামীকাল সন্ধ্যা পাঁচটায় booking করে দেব?",
    "unclear": "দুঃখিত, ভালো শোনা গেল না, আরেকবার বলবেন?",
    "ask_day_only": "অবশ্যই, আপনি কোন দিন আসতে চান?",
    "offer": "আগামীকাল সকাল দশটা, এগারোটা বা বিকেল চারটের সময় ফাঁকা আছে, কোনটা ঠিক হবে?",
    "no_slots": "সেদিন কোনো সময় ফাঁকা নেই, অন্য কোনো দিন বলবেন?",
    "sorry": "দুঃখিত, এই সময়টা book করা গেল না, অন্য কোনো সময় বলবেন?",
    "confirm_slot": "তাহলে কি আগামীকাল বিকেল চারটের booking পাকা করে দেব?",
    "ack": "হ্যাঁ, ঠিক আছে, বেশ, অবশ্যই",
    "ask_message": "ঠিক আছে, টিমের জন্য আপনার বার্তাটি কী?",
    "message_saved": "ঠিক আছে, আপনার বার্তা টিমের কাছে পৌঁছে দেওয়া হবে।",
    "connecting": "ঠিক আছে, এক মিনিট, এখনই যুক্ত করছি।",
    "booking_wait": "ঠিক আছে, এক মিনিট, booking হচ্ছে।",
    "style": (
        "Natural, polite, everyday spoken Bengali, the way a friendly receptionist in "
        "West Bengal talks on the phone. Write Bengali in Bengali script. "
        + _REGIONAL_NOTE
    ),
    "gender_f": "",
    "gender_m": "",
}

TEXT["kn"] = {
    "greeting_f": "ನಮಸ್ಕಾರ, ನಾನು {business} ನಿಂದ {name} ಮಾತನಾಡುತ್ತಿದ್ದೇನೆ. ನೀವು ಹೇಗಿದ್ದೀರಿ?",
    "greeting_m": "ನಮಸ್ಕಾರ, ನಾನು {business} ನಿಂದ {name} ಮಾತನಾಡುತ್ತಿದ್ದೇನೆ. ನೀವು ಹೇಗಿದ್ದೀರಿ?",
    "confirmed": "ಸರಿ, ನಿಮ್ಮ booking ಖಚಿತವಾಗಿದೆ.",
    "requested": "ಸರಿ, ನಿಮ್ಮ request ದಾಖಲಿಸಲಾಗಿದೆ, team ಕರೆ ಮಾಡಿ confirm ಮಾಡುತ್ತದೆ.",
    "goodbye": "ಕರೆ ಮಾಡಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು, ನಿಮ್ಮ ದಿನ ಶುಭವಾಗಿರಲಿ.",
    "last_word": "ಧನ್ಯವಾದಗಳು",
    "ask_help": "ಒಳ್ಳೆಯದು! ಇಂದು ನಾನು ನಿಮಗೆ ಹೇಗೆ ಸಹಾಯ ಮಾಡಲಿ?",
    "ask_name": "ಖಂಡಿತ, ನಿಮ್ಮ ಹೆಸರೇನು?",
    "ask_both": "ನೀವು ಯಾವ ದಿನ ಮತ್ತು ಎಷ್ಟು ಗಂಟೆಗೆ ಬರಲು ಬಯಸುತ್ತೀರಿ?",
    "ask_day": "ಸರಿ, ಯಾವ ದಿನ ಬರಲು ಬಯಸುತ್ತೀರಿ?",
    "ask_time": "ಸರಿ, ಎಷ್ಟು ಗಂಟೆಗೆ ಬರುತ್ತೀರಿ?",
    "confirm": "ಹಾಗಾದರೆ ನಾಳೆ ಸಂಜೆ ಐದು ಗಂಟೆಗೆ booking ಮಾಡಲೇ?",
    "unclear": "ಕ್ಷಮಿಸಿ, ಸರಿಯಾಗಿ ಕೇಳಿಸಲಿಲ್ಲ, ಇನ್ನೊಮ್ಮೆ ಹೇಳುತ್ತೀರಾ?",
    "ask_day_only": "ಖಂಡಿತ, ಯಾವ ದಿನ ಬರಲು ಬಯಸುತ್ತೀರಿ?",
    "offer": "ನಾಳೆ ಬೆಳಿಗ್ಗೆ ಹತ್ತು, ಹನ್ನೊಂದು ಅಥವಾ ಸಂಜೆ ನಾಲ್ಕು ಗಂಟೆಯ ಸಮಯ ಖಾಲಿ ಇದೆ, ಯಾವುದು ಸರಿ?",
    "no_slots": "ಆ ದಿನ ಯಾವ ಸಮಯವೂ ಖಾಲಿ ಇಲ್ಲ, ಬೇರೆ ದಿನ ಹೇಳುತ್ತೀರಾ?",
    "sorry": "ಕ್ಷಮಿಸಿ, ಆ ಸಮಯ book ಆಗಲಿಲ್ಲ, ಬೇರೆ ಸಮಯ ಹೇಳುತ್ತೀರಾ?",
    "confirm_slot": "ಹಾಗಾದರೆ ನಾಳೆ ಸಂಜೆ ನಾಲ್ಕು ಗಂಟೆಗೆ booking ಖಚಿತಪಡಿಸಲೇ?",
    "ack": "ಸರಿ, ಒಳ್ಳೆಯದು, ಹೌದು, ಖಂಡಿತ",
    "ask_message": "ಸರಿ, ತಂಡಕ್ಕೆ ನಿಮ್ಮ ಸಂದೇಶವೇನು?",
    "message_saved": "ಸರಿ, ನಿಮ್ಮ ಸಂದೇಶವನ್ನು ತಂಡಕ್ಕೆ ತಲುಪಿಸಲಾಗುವುದು.",
    "connecting": "ಸರಿ, ಒಂದು ನಿಮಿಷ, ಈಗ ಸಂಪರ್ಕಿಸುತ್ತಿದ್ದೇನೆ.",
    "booking_wait": "ಸರಿ, ಒಂದು ನಿಮಿಷ, booking ಆಗುತ್ತಿದೆ.",
    "style": (
        "Natural, polite, everyday spoken Kannada, the way a friendly receptionist in "
        "Karnataka talks on the phone. Write Kannada in Kannada script. "
        + _REGIONAL_NOTE
    ),
    "gender_f": "",
    "gender_m": "",
}

# What the customer should put in the Meta template. They create and submit it
# in WhatsApp Manager; Meta's approval is outside Ringent.
TEMPLATE_TEXT = {
    "hi": "नमस्ते {{1}}, {business} में आपका appointment {{2}} को {{3}} के लिए पक्का हो गया है। धन्यवाद!",
    "hinglish": "Hello {{1}}, {business} में आपका appointment {{2}} को {{3}} के लिए confirm हो गया है। Thank you!",
    "en": "Hi {{1}}, your appointment at {business} is booked for {{2}} at {{3}}. Thank you!",
    "mr": "नमस्कार {{1}}, {business} मधील तुमची appointment {{2}} रोजी {{3}} साठी पक्की झाली आहे. धन्यवाद!",
    "ta": "வணக்கம் {{1}}, {business} இல் உங்கள் appointment {{2}} அன்று {{3}} க்கு உறுதியாகியுள்ளது. நன்றி!",
    "te": "నమస్కారం {{1}}, {business} లో మీ appointment {{2}} న {{3}} కి ఖరారు అయింది. ధన్యవాదాలు!",
    "bn": "নমস্কার {{1}}, {business}-এ আপনার appointment {{2}} তারিখে {{3}} এর জন্য নিশ্চিত হয়েছে। ধন্যবাদ!",
    "kn": "ನಮಸ್ಕಾರ {{1}}, {business} ನಲ್ಲಿ ನಿಮ್ಮ appointment {{2}} ರಂದು {{3}} ಕ್ಕೆ ಖಚಿತವಾಗಿದೆ. ಧನ್ಯವಾದಗಳು!",
}

# What the settings pages call each language.
LABELS = {
    "hi": "Hindi",
    "hinglish": "Hinglish (Hindi and English mixed)",
    "en": "English",
    "mr": "Marathi",
    "ta": "Tamil",
    "te": "Telugu",
    "bn": "Bengali",
    "kn": "Kannada",
}

LANGUAGES = tuple(TEXT)
