import hashlib
import hmac
import json

from django.conf import settings
from django.http import JsonResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.csrf import csrf_exempt

from .handlers import handle_message
from .utils import send_whatsapp_message


def _valid_signature(request):
    """Verify Meta's X-Hub-Signature-256 header.

    In development, a missing app secret is tolerated so local webhook tests
    still work. In production the secret is mandatory.
    """
    secret = settings.WHATSAPP_APP_SECRET
    if not secret:
        return settings.DEBUG

    signature = request.headers.get("X-Hub-Signature-256", "")
    if not signature.startswith("sha256="):
        return False

    expected = "sha256=" + hmac.new(
        secret.encode("utf-8"), request.body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


@method_decorator(csrf_exempt, name="dispatch")
class WhatsAppWebhook(View):

    def get(self, request):
        mode = request.GET.get("hub.mode")
        token = request.GET.get("hub.verify_token")
        challenge = request.GET.get("hub.challenge")

        if mode == "subscribe" and token == settings.WHATSAPP_VERIFY_TOKEN:
            return JsonResponse(int(challenge), safe=False)

        return JsonResponse({"error": "verification failed"}, status=403)

    def post(self, request):
        if not _valid_signature(request):
            return JsonResponse({"error": "invalid signature"}, status=403)

        try:
            data = json.loads(request.body)
            value = data["entry"][0]["changes"][0]["value"]

            # Ignore status updates
            if "messages" not in value:
                return JsonResponse({"status": "ignored"})

            msg = value["messages"][0]
            phone = msg["from"]

            if msg["type"] == "text":
                message = msg["text"]["body"]
            elif msg["type"] == "interactive":
                message = msg["interactive"]["button_reply"]["id"]
            else:
                return JsonResponse({"status": "unsupported"})

            handled = handle_message(phone, message)

            if not handled:
                send_whatsapp_message(phone, "Unknown command")

        except Exception:
            # Meta retries on non-2xx. Always acknowledge so a single bad
            # payload does not cause an infinite retry storm.
            pass

        return JsonResponse({"status": "ok"})
