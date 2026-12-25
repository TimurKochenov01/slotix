from django.contrib import admin
from .models import Business

@admin.register(Business)
class BusinessAdmin(admin.ModelAdmin):
    list_display = ('name', 'owner', 'trial_until', 'paid_until', 'lifetime')
    search_fields = ('name', 'slug')
