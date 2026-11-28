"""The kinds of small business the ready-made agent can be set up for.

Data only. Each industry says who the agent is, what the caller is arranging,
what the agent must be careful about, and which extra details it asks for before
the day and time (one question each, in this order). Everything else, the flow
and the guardrails that make it work on the managed model, is shared and lives
in ``smb_template``.

Keep each industry to one or two extra details: every one is another turn on a
phone call.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Detail:
    """One extra thing to learn from the caller, asked in a step of its own."""

    key: str  # variable name it is extracted into
    title: str  # step name, e.g. "Ask Service"
    pathway: str  # label of the pathway leaving the step, e.g. "Service received"
    what: str  # English description used in the prompt, e.g. "the service they want"
    ask: dict[str, str]  # language -> an example question
    hint: str  # extraction hint


@dataclass(frozen=True)
class Industry:
    key: str
    role: str  # "phone receptionist of a salon"
    arranging: str  # what the caller is arranging: "an appointment"
    intent_hint: str  # how a caller says they want it
    details: tuple[Detail, ...] = ()
    # Industry-specific cautions, added to the hard rules of the global prompt.
    rules: tuple[str, ...] = field(default_factory=tuple)
    # (variable, hint) pulled from the transcript after the call: no extra question,
    # so no extra turn. Use it for what the owner wants to know but callers say anyway.
    captured: tuple[tuple[str, str], ...] = ()


_NO_PRICES = (
    "Never quote a price, discount or offer unless it is written in the business "
    "details. If asked, say the team will share it."
)

INDUSTRIES: dict[str, Industry] = {
    industry.key: industry
    for industry in (
        Industry(
            key="salon",
            role="phone receptionist of a salon",
            arranging="an appointment",
            intent_hint="an appointment, a booking or a service",
            details=(
                Detail(
                    key="service",
                    title="Ask Service",
                    pathway="Service received",
                    what="the service they want (haircut, facial, colour and so on)",
                    ask={
                        "hi": "ज़रूर, आप कौन सी सर्विस लेना चाहेंगे?",
                        "en": "Sure, which service would you like?",
                    },
                    hint="The service the caller wants.",
                ),
            ),
            rules=(
                _NO_PRICES,
                "Never advise on skin or hair problems, allergies or reactions, and "
                "never promise a result; the stylist will talk it through in person.",
            ),
            captured=(
                ("concern", "Any allergy, skin or hair concern the caller mentioned."),
                ("preferred_stylist", "A stylist the caller asked for, if any."),
            ),
        ),
        Industry(
            key="clinic",
            role="phone receptionist of a clinic or doctor's practice",
            arranging="an appointment",
            intent_hint="an appointment or wanting to see the doctor",
            details=(
                Detail(
                    key="visit_reason",
                    title="Ask Reason",
                    pathway="Reason received",
                    what="in a few words, what the visit is about",
                    ask={
                        "hi": "ठीक है, डॉक्टर को किस वजह से दिखाना है?",
                        "en": "Okay, what is the visit for?",
                    },
                    hint="A few words on why the caller wants to see the doctor.",
                ),
            ),
            rules=(
                "You are not a doctor. Never give medical advice, a diagnosis, a "
                "medicine or a dose, and never say whether something is serious.",
                "If the caller describes an emergency (chest pain, trouble "
                "breathing, heavy bleeding, an accident, a child in danger), do not "
                "book. Say once that they should go to the nearest hospital or call "
                "112 right now, then stop.",
            ),
            captured=(
                ("doctor_asked_for", "A doctor the caller asked for, if any."),
                ("patient_name", "The patient's name, if it is not the caller."),
                (
                    "urgent",
                    "yes if the caller described an emergency or said it is urgent, else no.",
                ),
            ),
        ),
        Industry(
            key="real_estate",
            role="phone assistant of a real estate business",
            arranging="a site visit",
            intent_hint="buying, renting, or seeing a property, flat, house or plot",
            details=(
                Detail(
                    key="buy_or_rent",
                    title="Ask Buy or Rent",
                    pathway="Buy or rent received",
                    what="whether they want to buy or to rent",
                    ask={
                        "hi": "आप प्रॉपर्टी खरीदना चाहते हैं या किराये पर लेना?",
                        "en": "Are you looking to buy or to rent?",
                    },
                    hint="Whether the caller wants to buy or rent.",
                ),
                Detail(
                    key="preferred_area",
                    title="Ask Area",
                    pathway="Area received",
                    what="which area or locality they are looking in",
                    ask={
                        "hi": "आप किस एरिया में देख रहे हैं?",
                        "en": "Which area are you looking in?",
                    },
                    hint="The area or locality the caller is interested in.",
                ),
            ),
            rules=(
                "Never state a price, availability, rental yield, return on "
                "investment or legal status of any property unless it is written in "
                "the business details. Never promise that a property will gain value.",
                "You collect the caller's interest and arrange a site visit; the "
                "team gives the details.",
            ),
            captured=(
                ("budget", "The caller's budget, if they said one."),
                (
                    "property_type",
                    "The kind of property (2BHK, plot, shop, ...), if they said.",
                ),
                ("timeline", "When they want to move in or buy, if they said."),
            ),
        ),
        Industry(
            key="restaurant",
            role="phone receptionist of a restaurant",
            arranging="a table",
            intent_hint="booking a table or a reservation",
            details=(
                Detail(
                    key="guests",
                    title="Ask Guests",
                    pathway="Guests received",
                    what="how many people will come",
                    ask={
                        "hi": "ठीक है, कितने लोग आएँगे?",
                        "en": "Okay, how many people will be coming?",
                    },
                    hint="The number of people in the party.",
                ),
            ),
            rules=(
                "Never promise anything about ingredients, allergens or special "
                "diets; say the team will help when they arrive.",
                _NO_PRICES,
            ),
            captured=(
                (
                    "occasion",
                    "A birthday, anniversary or other occasion, if mentioned.",
                ),
                (
                    "dietary_needs",
                    "Allergies, Jain, vegan or other diet needs the caller mentioned.",
                ),
            ),
        ),
        Industry(
            key="gym",
            role="phone receptionist of a gym or fitness studio",
            arranging="a free trial session",
            intent_hint="joining, a trial session, or membership",
            rules=(
                _NO_PRICES,
                "Never give health, diet or medical advice, and never promise weight "
                "loss, muscle gain or any other result.",
            ),
            captured=(
                (
                    "service_wanted",
                    "What the caller wants: trial session, personal training, membership (which plan), or only information.",
                ),
                (
                    "fitness_goal",
                    "The caller's fitness goal, if they said one (weight loss, muscle gain, ...).",
                ),
                (
                    "experience_level",
                    "Beginner, some experience or regular, if the caller said.",
                ),
                (
                    "preferred_trainer",
                    "A trainer or a shift (morning, afternoon, evening) the caller asked for, if any.",
                ),
            ),
        ),
        Industry(
            key="coaching",
            role="phone receptionist of a coaching institute",
            arranging="a demo class or counselling visit",
            intent_hint="a course, a class, admission or a demo",
            details=(
                Detail(
                    key="course",
                    title="Ask Course",
                    pathway="Course received",
                    what="which course or class they are asking about",
                    ask={
                        "hi": "आप किस कोर्स या क्लास के बारे में पूछ रहे हैं?",
                        "en": "Which course or class is it for?",
                    },
                    hint="The course or class the caller is interested in.",
                ),
            ),
            rules=(
                _NO_PRICES,
                "Never promise results, ranks or selections.",
            ),
            captured=(
                ("student_class", "The student's current class or exam year, if said."),
                ("student_name", "The student's name, if it is not the caller."),
            ),
        ),
        Industry(
            key="car_service",
            role="phone receptionist of a car or bike service centre",
            arranging="a service slot",
            intent_hint="servicing, repair or a check-up of a vehicle",
            details=(
                Detail(
                    key="vehicle",
                    title="Ask Vehicle",
                    pathway="Vehicle received",
                    what="which vehicle it is (make and model)",
                    ask={
                        "hi": "आपकी गाड़ी कौन सी है?",
                        "en": "Which vehicle is it?",
                    },
                    hint="The make and model of the vehicle.",
                ),
            ),
            rules=(
                "Never give a repair cost or a diagnosis over the phone.",
                _NO_PRICES,
            ),
            captured=(
                (
                    "problem_described",
                    "The vehicle's problem in the caller's words, if any.",
                ),
                ("pickup_needed", "yes if the caller wants pickup and drop, else no."),
            ),
        ),
        Industry(
            key="shop",
            role="phone assistant of a shop",
            arranging="a visit",
            intent_hint="visiting the shop, an order, or an item",
            rules=(
                _NO_PRICES,
                "Never say that an item is in stock, or promise a delivery date, "
                "unless it is written in the business details.",
            ),
            captured=(
                ("item_wanted", "The item, model or product the caller asked about."),
                ("budget", "The caller's budget, if they said one."),
            ),
        ),
        Industry(
            key="other",
            role="phone receptionist of a business",
            arranging="an appointment",
            intent_hint="an appointment or a booking",
            rules=(_NO_PRICES,),
        ),
    )
}
