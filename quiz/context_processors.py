from .roles import is_teacher


def role(request):
    return {'is_teacher': is_teacher(request.user)}
