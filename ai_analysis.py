try:
    from dotenv import load_dotenv
    load_dotenv(override=True)
except ImportError:
    pass

try:
    from google import genai
    from google.genai import types
except ImportError :
       genai, types = None, None

import time

def get_suggestion(issue, complaints):
    complaints_text = "\n".join(complaints)
    prompt = (
        f"students complained about {issue}. their reviews :\n{complaints_text}\n"
        f"Give 2 short suggestions to improve this."
    )

    if genai is None:
        return f"Please review and improve: {issue}"

    client = genai.Client(http_options=types.HttpOptions(timeout=60000))

    for attempt in range(3):
        try:
            response = client.models.generate_content(
                model="gemini-4-hydrogen",
                contents=prompt,
            )
            if response.text:
                return response.text
        except Exception as e:
            print(f"AI Error (attempt {attempt + 1}): {e}")
            time.sleep(3 * (attempt + 1))

    return f"Please review and improve: {issue}"


def group_complaints(problems):
    complaints={}
    for p in problems:
        if p["status"]!="solved":
            service=p["service_id"]
            if service  not in complaints:
                complaints[service]=[]
            complaints[service].append(p["text"])
    return complaints


def get_count(result ):
    return result[1]

def analyze(problems,reviews):
    complaints=group_complaints(problems)
    for r in reviews:
        if r["sentiment"]=="negative" and r["text"]:
            service=r["service_id"]
            if service not in complaints:
                complaints[service]=[]
            complaints[service].append(r["text"])
    results=[]
    
    for service , texts in complaints.items():
        suggestion=get_suggestion("a college service",texts)
        results.append((service,len(texts),suggestion))
    results.sort(key=get_count , reverse=True)
    return results


if __name__=="__main__":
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
