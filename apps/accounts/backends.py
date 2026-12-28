from django.contrib.auth.backends import BaseBackend

from .models import User


class EmailBackend(BaseBackend):
    def authenticate(self, request, email=None, password=None, **kwargs):
        if not email or password is None:
            return None
        user = User.objects.filter(email=User.objects.normalize(email)).first()
        if user is None:
            User().set_password(password)  # zamanlama farkını azalt
            return None
        if user.check_password(password) and user.status == "active":
            return user
        return None

    def get_user(self, user_id):
        user = User.objects.filter(pk=user_id).first()
        return user if user and user.status == "active" else None
