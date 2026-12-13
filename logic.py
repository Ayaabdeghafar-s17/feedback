"""
Business logic for Reviews Analyzer.

الطبقة اللي في النص: بتاخد من الـ UI، بتتحقق وتطبق القواعد،
وبعدين تكلم الداتا بيز (database.py) والـ AI (ai_analysis.py).

قاعدة عامة: أي دالة بتغيّر حاجة بترجع "OK" لو نجحت،
أو رسالة الخطأ لو فشلت، والـ UI يعرضها للمستخدم.
"""

import hashlib
import hmac
import re
import secrets

import database

NATIONAL_ID_PATTERN = r"30[0-9]{12}"
MIN_PASSWORD_LENGTH = 6
MAX_TEXT_LENGTH = 200
HASH_ITERATIONS = 310_000


def _clean(value):
    """بيحول None لنص فاضي وبيشيل المسافات الزيادة."""
    if value is None:
        return ""
    return str(value).strip()


# ------------------------------------------------------------------
# تشفير الباسورد
# ------------------------------------------------------------------

def hash_password(password):
    salt = secrets.token_bytes(16)
    hash_bytes = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, HASH_ITERATIONS
    )
    return salt.hex() + "$" + hash_bytes.hex()


def verify_password(password, stored):
    if stored is None or "$" not in stored or password is None:
        return False
    try:
        salt_hex, hash_hex = stored.split("$")
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False
    new_hash = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, HASH_ITERATIONS
    )
    return hmac.compare_digest(new_hash.hex(), hash_hex)


# ------------------------------------------------------------------
# حسابات الطلبة والأدمن
# ------------------------------------------------------------------

def create_student_account(ssn, email, password, confirm):
    ssn = _clean(ssn)
    email = _clean(email)
    password = password or ""
    confirm = confirm or ""

    if re.fullmatch(NATIONAL_ID_PATTERN, ssn) is None:
        return "الرقم القومي لازم 14 رقم ويبدأ بـ 30"
    if "@" not in email or "." not in email.split("@")[-1]:
        return "الإيميل غير صحيح"
    if len(password) < MIN_PASSWORD_LENGTH:
        return "الباسورد لازم يكون 6 حروف على الأقل"
    if password != confirm:
        return "الباسورد وتأكيده مش متطابقين"

    student = database.check_student(ssn)
    if student is None:
        return "الرقم القومي غير مسجل في كشف الطلبة"
    if student["password_hash"] is not None:
        return "الحساب موجود قبل كده، سجّلي دخول"

    done = database.create_student_password(ssn, email, hash_password(password))
    if done:
        return "OK"
    return "الإيميل مش مطابق للمسجل عند شؤون الطلبة"


def login_student(ssn, password):
    student = database.check_student(_clean(ssn))
    if student is None:
        return None
    if not verify_password(password, student["password_hash"]):
        return None
    return {"user_id": student["user_id"], "name": student["name"], "role": "student"}


def login_admin(email, password):
    admin = database.get_user_by_email(_clean(email), "admin")
    if admin is None:
        return None
    if not verify_password(password, admin["password_hash"]):
        return None
    return {"user_id": admin["user_id"], "name": admin["name"], "role": "admin"}


# ------------------------------------------------------------------
# الخدمات
# ------------------------------------------------------------------

def get_services():
    """الخدمات المفتوحة للتقييم بس."""
    services = []
    for s in database.select_service(active_only=True):
        services.append({"id": s["service_id"], "name": s["service_name"]})
    return services


def get_all_services():
    """كل الخدمات (المفتوحة والمقفولة)."""
    services = []
    for s in database.select_service():
        services.append({
            "id": s["service_id"],
            "name": s["service_name"],
            "description": s["description"],
            "active": s["is_active"] == 1,
        })
    return services


def _find_service(service_id):
    for s in get_all_services():
        if s["id"] == service_id:
            return s
    return None


def add_service(name, description, is_active, role):
    if role != "admin":
        return "غير مسموح"
    name = _clean(name)
    description = _clean(description)
    if name == "":
        return "اكتبي اسم الخدمة"
    for s in get_all_services():
        if s["name"].lower() == name.lower():
            return "الخدمة دي موجودة قبل كده"
    if description == "":
        description = name
    flag = 1 if is_active else 0
    database.insert_services([(name, description, flag)])
    return "OK"


def set_service_active(service_id, is_active, role):
    if role != "admin":
        return "غير مسموح"
    flag = 1 if is_active else 0
    if database.update_service_status(service_id, flag):
        return "OK"
    return "الخدمة مش موجودة"


def remove_service(service_id, role):
    if role != "admin":
        return "غير مسموح"
    for r in get_reviews():
        if r["service_id"] == service_id:
            return "الخدمة عليها تقييمات، اقفليها بدل ما تمسحيها"
    for p in get_problems():
        if p["service_id"] == service_id:
            return "الخدمة عليها مشاكل، اقفليها بدل ما تمسحيها"
    if not hasattr(database, "delete_service"):
        return "مسح الخدمة مش متاح في الداتا بيز حالياً، اقفليها بدل ما تمسحيها"
    if database.delete_service(service_id):
        return "OK"
    return "الخدمة مش موجودة"


# ------------------------------------------------------------------
# التقييمات
# ------------------------------------------------------------------

def _to_rating(rating):
    """بيحول التقييم لرقم من 1 لـ 5. الـ UI بيبعته نص زي "4" فلازم نحوله.
    لو مش صالح بيرجع None."""
    try:
        rating = int(rating)
    except (TypeError, ValueError):
        return None
    if rating < 1 or rating > 5:
        return None
    return rating


def validate_review(service_id, rating, text):
    if service_id is None:
        return "اختاري الخدمة"
    if _to_rating(rating) is None:
        return "التقييم لازم يكون رقم من 1 لـ 5"
    if len(_clean(text)) > MAX_TEXT_LENGTH:
        return "الملاحظة طويلة، الحد الأقصى 200 حرف"
    return "OK"


def add_review(user_id, service_id, rating, text=""):
    result = validate_review(service_id, rating, text)
    if result != "OK":
        return result
    service = _find_service(service_id)
    if service is None:
        return "الخدمة مش موجودة"
    if not service["active"]:
        return "الخدمة دي مقفولة دلوقتي ومينفعش تتقيّم"
    text = _clean(text)
    database.submit_review(user_id, service_id, _to_rating(rating), text or None)
    return "OK"


def delete_my_review(review_id, user_id):
    if database.delete_review(review_id, user_id):
        return "OK"
    return "التقييم مش موجود أو مش بتاعك"


def delete_review_as_admin(review_id, role):
    if role != "admin":
        return "غير مسموح"
    for r in get_reviews():
        if r["id"] == review_id:
            database.delete_review(review_id, r["user_id"])
            return "OK"
    return "التقييم مش موجود"


def get_reviews():
    reviews = []
    for r in database.select_reviews():
        reviews.append({
            "id": r["review_id"],
            "user_id": r["user_id"],
            "service_id": r["service_id"],
            "text": r["feedback"],
            "rating": r["rating"],
            "sentiment": r["sentiment"],
            "date": r["created_at"],
        })
    return reviews


def filter_reviews(search="", service_id=None, sentiment=None, service_active=None):
    active_by_id = {}
    for s in get_all_services():
        active_by_id[s["id"]] = s["active"]

    result = []
    for r in get_reviews():
        if service_id is not None and r["service_id"] != service_id:
            continue
        if sentiment is not None and r["sentiment"] != sentiment:
            continue
        if service_active is not None and active_by_id.get(r["service_id"]) != service_active:
            continue
        if search.strip() != "":
            text = r["text"] or ""
            if search.strip().lower() not in text.lower():
                continue
        result.append(r)
    return result


# ------------------------------------------------------------------
# المشاكل
# ------------------------------------------------------------------

def validate_problem(service_id, description):
    if service_id is None:
        return "اختاري الخدمة"
    description = _clean(description)
    if description == "":
        return "اكتبي وصف المشكلة"
    if len(description) > MAX_TEXT_LENGTH:
        return "الوصف طويل، الحد الأقصى 200 حرف"
    return "OK"


def add_problem(user_id, service_id, description):
    result = validate_problem(service_id, description)
    if result != "OK":
        return result
    if _find_service(service_id) is None:
        return "الخدمة مش موجودة"
    database.insert_problem(user_id, service_id, _clean(description))
    return "OK"


def change_problem_status(problem_id, new_status, role):
    if role != "admin":
        return "غير مسموح"
    if new_status not in ["pending", "in progress", "solved"]:
        return "حالة غير صحيحة"
    if database.update_problem_status(problem_id, new_status):
        return "OK"
    return "المشكلة مش موجودة"


def get_problems():
    problems = []
    for p in database.select_problem():
        problems.append({
            "id": p["problem_id"],
            "user_id": p["user_id"],
            "service_id": p["service_id"],
            "text": p["description"],
            "status": p["status"],
            "date": p["created_at"],
        })
    return problems


# ------------------------------------------------------------------
# الإحصائيات والتقارير
# ------------------------------------------------------------------

def get_average(service_id):
    ratings = []
    for r in get_reviews():
        if r["service_id"] == service_id:
            ratings.append(r["rating"])
    if len(ratings) == 0:
        return 0
    return round(sum(ratings) / len(ratings), 1)


def get_sentiment_counts():
    counts = {"positive": 0, "neutral": 0, "negative": 0}
    for r in get_reviews():
        if r["sentiment"] in counts:
            counts[r["sentiment"]] += 1
    return counts


def get_dashboard_stats():
    reviews = get_reviews()
    total = len(reviews)
    sentiment = get_sentiment_counts()

    ratings = []
    for r in reviews:
        ratings.append(r["rating"])

    average = 0
    positive_percent = 0
    if total > 0:
        average = round(sum(ratings) / total, 1)
        positive_percent = round(sentiment["positive"] / total * 100)

    service_averages = []
    for s in get_all_services():
        count = 0
        for r in reviews:
            if r["service_id"] == s["id"]:
                count += 1
        service_averages.append({
            "id": s["id"],
            "name": s["name"],
            "average": get_average(s["id"]),
            "count": count,
            "active": s["active"],
        })

    return {
        "total": total,
        "average": average,
        "positive_percent": positive_percent,
        "services_count": len(service_averages),
        "sentiment": sentiment,
        "service_averages": service_averages,
    }


def get_export_rows():
    stats = get_dashboard_stats()
    rows = [("section", "item", "value", "details")]
    rows.append(("overview", "total_reviews", stats["total"], ""))
    rows.append(("overview", "average_rating", stats["average"], "Scale: 1 to 5"))
    for label in ["positive", "neutral", "negative"]:
        rows.append(("sentiment", label, stats["sentiment"][label], ""))
    for s in stats["service_averages"]:
        status = "Active" if s["active"] else "Locked"
        rows.append(("service", s["name"], s["average"], str(s["count"]) + " review(s); " + status))
    return rows


def get_report():
    """تحليل الـ AI. بيكلم Gemini لكل خدمة فمتناديش عليها كل ما الشاشة تفتح،
    الأفضل تتنادى من زرار. لو الـ AI مش شغال بيرجع قايمة فاضية."""
    try:
        import ai_analysis
        service_map = {s["id"]: s["name"] for s in get_all_services()}
        return ai_analysis.analyze(get_problems(), get_reviews(), service_names=service_map)
    except Exception as error:
        print("AI report error:", error)
        return []


# ------------------------------------------------------------------
# دوال مخصوصة للـ UI
# الـ UI شغال بأسماء خدمات مش أرقام، وبحروف كبيرة في الـ sentiment،
# فالدوال دي بتحول البيانات للشكل اللي هو متعود عليه.
# ------------------------------------------------------------------

# أسماء في الداتا بيز مكتوبة مختلف عن اللي الـ UI عامل لها ترجمة عربي
UI_SERVICE_NAMES = {
    "Labs": "Laboratories",
    "Student affairs": "Student Affairs",
}


def _ui_name(name):
    return UI_SERVICE_NAMES.get(name, name)


def _service_names_by_id():
    names = {}
    for s in get_all_services():
        names[s["id"]] = _ui_name(s["name"])
    return names


def get_services_for_ui():
    """كل الخدمات بشكل الـ UI. الخدمة المقفولة بتظهر "Upcoming" ومينفعش تتقيّم."""
    services = []
    for s in get_all_services():
        services.append({
            "id": s["id"],
            "name": _ui_name(s["name"]),
            "time_gated": not s["active"],
            "released": s["active"],
            "available_from": None,
            "available_until": None,
        })
    return services


def get_reviews_for_ui():
    """التقييمات بشكل الـ UI. مفيش user_id عشان التقييم يفضل مجهول."""
    names = _service_names_by_id()
    reviews = []
    for r in get_reviews():
        reviews.append({
            "id": r["id"],
            "service": names.get(r["service_id"], ""),
            "rating": r["rating"],
            "sentiment": (r["sentiment"] or "neutral").capitalize(),
            "method": "Rule-Based Fallback",
            "comment": r["text"] or "",
            "created": (r["date"] or "")[:10],
        })
    return reviews


def get_report_for_ui():
    """نتيجة الـ AI بأسماء الخدمات بدل الأرقام: (الخدمة، عدد الشكاوى، الاقتراح)."""
    names = _service_names_by_id()
    rows = []
    for service_id, count, suggestion in get_report():
        rows.append((names.get(service_id, ""), count, suggestion))
    return rows
