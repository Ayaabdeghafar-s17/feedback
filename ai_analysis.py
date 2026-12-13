from dotenv import load_dotenv
from google import genai

load_dotenv(override=True)


def get_suggestion(issue, complaints):
    complaints_text = "\n".join(complaints)
    prompt = (
        f"students complained about {issue}. their reviews :\n{complaints_text}\n"
        "Give 2 short suggestions to fix this. Plain text only, no introduction, no ** symbols."
    )
    try:
        client = genai.Client()
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
        )
        return response.text
    except Exception as e:
        print("AI Error :", e)
        return f"Please review and improve: {issue}"


def group_complaints(problems):
    complaints = {}
    for p in problems:
        if p["status"] != "solved":
            service = p["service_id"]
            if service not in complaints:
                complaints[service] = []
            complaints[service].append(p["text"])
    return complaints


def get_count(result):
    return result[1]


def analyze(problems, reviews, service_names=None):
    service_names = service_names or {}
    complaints = group_complaints(problems)
    for r in reviews:
        if r["sentiment"] == "negative" and r["text"]:
            service = r["service_id"]
            if service not in complaints:
                complaints[service] = []
            complaints[service].append(r["text"])

    results = []
    for service, texts in complaints.items():
        issue_label = service_names.get(service, "a college service")
        suggestion = get_suggestion(issue_label, texts)
        results.append((service, len(texts), suggestion))

    results.sort(key=get_count, reverse=True)
    return results


if __name__ == "__main__":
    problems = [
        {"service_id": 1, "text": "wifi is slow", "status": "pending"},
        {"service_id": 2, "text": "no chairs", "status": "pending"},
        {"service_id": 1, "text": "wifi disconnects", "status": "pending"},
        {"service_id": 2, "text": "library is noisy", "status": "solved"},
        {"service_id": 2, "text": "chairs are broken", "status": "pending"},
    ]
    reviews = [
        {"service_id": 2, "text": "too noisy to study", "sentiment": "negative"},
        {"service_id": 1, "text": "great speed", "sentiment": "positive"},
    ]
    for result in analyze(problems, reviews):
        print(result)
        print("-----")
