from .workspaces import active_business
from django.contrib.auth.decorators import login_required
from django.shortcuts import render, redirect
from django.views.decorators.clickjacking import xframe_options_exempt
from .models import Business


@login_required(login_url="/")
@xframe_options_exempt
def subscription(request):
    business = active_business(request)
    if business is None:
        return redirect("/#settings")
    return render(request, "subscription.html", {"business": business})
