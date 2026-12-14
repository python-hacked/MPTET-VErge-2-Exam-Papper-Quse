from functools import wraps

from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect

from .models import UserProfile


def user_role(user):
    if not getattr(user, 'is_authenticated', False):
        return UserProfile.STUDENT
    try:
        return user.profile.role
    except UserProfile.DoesNotExist:
        return UserProfile.STUDENT


def is_teacher(user):
    """Teacher and admin both manage papers. Students only attempt tests."""
    return user_role(user) in (UserProfile.TEACHER, UserProfile.ADMIN)


def student_required(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if is_teacher(request.user):
            return redirect('quiz:teacher')
        return view(request, *args, **kwargs)
    return wrapped


def teacher_required(view):
    @login_required(login_url='quiz:login')
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not is_teacher(request.user):
            return redirect('quiz:tests')
        return view(request, *args, **kwargs)
    return wrapped
