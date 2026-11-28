import os
import re

from django.conf import settings
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt


def product_capture_view(request):
    return render(request, "product_capture.html")


@csrf_exempt
def save_images(request):
    if request.method == "POST":
        raw_product_id = request.POST.get("product_id", "unknown")
        product_id = re.sub(r"[^A-Za-z0-9_-]", "_", raw_product_id)

        base_path = os.path.join(
            settings.MEDIA_ROOT, "catalog_capture", product_id
        )
        os.makedirs(base_path, exist_ok=True)

        for i in range(1, 6):
            file = request.FILES.get(f"image_{i}")
            if file:
                with open(os.path.join(base_path, f"{i}.jpg"), "wb+") as f:
                    for chunk in file.chunks():
                        f.write(chunk)

        return JsonResponse({"status": "ok"})

    return JsonResponse({"status": "method not allowed"}, status=405)
