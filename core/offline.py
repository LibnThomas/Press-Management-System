"""The app's own page for when it can't be reached, instead of the browser's or Cloudflare's error page.

    /sw.js       service worker: keeps the "can't reach the system" page on each phone / computer and shows it
                 whenever the app doesn't answer (the computer that runs it is off or restarting, its internet
                 is down, or the Cloudflare tunnel isn't running - Cloudflare then answers 502 / 52x / 530)
    /offline/    that page (opened directly it is a preview)
    /healthz     "ok" while the app runs; the page checks it and opens the real page as soon as the app is back

Errors inside the app (page not found, no access, server error) use templates/404.html, 403.html, 500.html...
when DJANGO_DEBUG=false. The service worker works on https addresses and on localhost; for visitors whose
device has never opened the app, see deploy/cloudflare-error-worker.js.
"""
import hashlib

from django.http import HttpResponse
from django.shortcuts import render

from .models import CompanyProfile, SystemConfig
from .themes import brand_colours

OFFLINE_VERSION = 1  # raise when templates/offline.html or templates/sw.js change


def service_worker(request):
    company = CompanyProfile.get()
    config = SystemConfig.get()
    brand = brand_colours(config)
    # a new logo, company name or theme makes a new service worker, which keeps the new page
    stamp = hashlib.md5(
        f"{OFFLINE_VERSION}|{company.logo_url}|{company.name}|{sorted(brand.items())}".encode()).hexdigest()[:10]
    response = render(request, "sw.js", {"version": stamp, "logo_url": company.logo_url},
                      content_type="application/javascript; charset=utf-8")
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache"
    return response


def offline_page(request):
    # the service worker keeps this copy and shows it at whatever address could not be opened;
    # the page itself tells a preview (opened at /offline/) from the real thing
    response = render(request, "offline.html")
    response["Cache-Control"] = "no-cache"
    return response


def healthz(request):
    response = HttpResponse("ok", content_type="text/plain")
    response["Cache-Control"] = "no-store"
    return response
