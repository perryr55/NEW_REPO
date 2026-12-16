"""Category prototypes for the priority inbox.

Each category is described by a handful of short texts. An email is assigned to
the category whose prototypes its bge-m3 embedding is closest to: a few-shot
classifier with no training run and no LLM call per email. Adding or editing a
sentence here changes the classifier, so it is easy to adapt to one person's mail.
"""

CATEGORIES: dict[str, list[str]] = {
    "action_needed": [
        "A person asks me to reply, confirm, review, sign or send something.",
        "Could you please confirm your availability for the interview by tomorrow?",
        "Please review the attached draft and share your comments before Friday.",
        "Kindly fill in the form and send it back to me.",
        "Can you let me know whether you will attend the meeting?",
        "Your professor asks you to submit the lab report correction.",
    ],
    "opportunity": [
        "An internship, job, fellowship, research position or scholarship that I could apply for.",
        "We are hiring summer interns. Apply before the deadline.",
        "Applications are open for the quantitative research internship program.",
        "New jobs matching your profile: software engineering intern, data science intern.",
        "Call for applications: research fellowship with stipend.",
        "Placement cell: company registration open for pre-final year students.",
    ],
    "event_deadline": [
        "An event, meeting, exam, webinar, workshop or submission deadline with a date.",
        "Reminder: the workshop starts on Saturday at 10 am. Register here.",
        "The submission deadline for the assignment is 20 December, 11:59 pm.",
        "Your interview is scheduled for Monday at 3 pm IST.",
        "Hackathon registrations close this Sunday.",
        "Exam timetable and venue for the end-semester examinations.",
    ],
    "personal": [
        "A personal message from a friend or family member.",
        "Hey, how are you? Long time no see, let's catch up this weekend.",
        "Thanks for yesterday, it was great to meet you.",
        "Happy birthday! Hope you have a wonderful day.",
        "Photos from the trip are attached, have a look.",
    ],
    "update": [
        "An informational update or announcement that needs no reply.",
        "Your application status has been updated. No action is required.",
        "The class tomorrow has been moved to room 201.",
        "Your request has been received and is being processed.",
        "Project update: the new version has been deployed.",
        "Security alert: a new sign-in to your account from a Mac.",
    ],
    "newsletter": [
        "A newsletter, digest or blog post sent to many subscribers.",
        "This week's top stories in AI and machine learning.",
        "Weekly digest: articles, papers and links you might have missed.",
        "Read the latest issue of our newsletter.",
        "Monthly roundup from the community. Unsubscribe at any time.",
    ],
    "promotion": [
        "A marketing promotion, sale, discount or advertisement.",
        "Flat 50% off on all courses. Offer ends tonight!",
        "Upgrade to premium today and save 30%.",
        "Exclusive deal just for you. Shop now.",
        "Try our new product free for 14 days.",
    ],
    "transactional": [
        "A receipt, order confirmation, booking, payment, OTP or verification code.",
        "Your one-time password is 482913. It expires in 10 minutes.",
        "Payment received: your order has been confirmed.",
        "Your train ticket booking is confirmed. PNR 1234567890.",
        "Reset your password using the link below.",
        "Invoice for your subscription is attached.",
    ],
}

# Ordered from most to least important for sorting ties and for the briefing.
CATEGORY_WEIGHT = {
    "action_needed": 25, "opportunity": 15, "event_deadline": 15, "personal": 10,
    "update": 0, "transactional": -5, "newsletter": -20, "promotion": -25,
}