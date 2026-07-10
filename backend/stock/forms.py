from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm, SetPasswordForm
from django.contrib.auth.models import User, Group
from django.core.exceptions import ValidationError

from .roles import MAX_UTILISATEURS_PAR_ROLE, ROLES_DISPONIBLES

_WIDGET_TEXT = lambda ph='': forms.TextInput(attrs={'class': 'form-control', 'placeholder': ph})
_WIDGET_PASS = lambda ph='': forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': ph})
_WIDGET_SELECT = lambda: forms.Select(attrs={'class': 'form-select'})


class ConnexionForm(AuthenticationForm):
    username = forms.CharField(
        label="Nom d'utilisateur",
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Identifiant',
            'autofocus': True,
        }),
    )
    password = forms.CharField(
        label="Mot de passe",
        widget=forms.PasswordInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': '••••••••',
        }),
    )


class UtilisateurCreationForm(UserCreationForm):
    first_name = forms.CharField(label="Prénom", max_length=30, widget=_WIDGET_TEXT('Prénom'))
    last_name = forms.CharField(label="Nom", max_length=150, widget=_WIDGET_TEXT('Nom'))
    username = forms.CharField(label="Identifiant", widget=_WIDGET_TEXT("nom_utilisateur"))
    password1 = forms.CharField(label="Mot de passe", widget=_WIDGET_PASS('••••••••'))
    password2 = forms.CharField(label="Confirmer", widget=_WIDGET_PASS('••••••••'))
    role = forms.ChoiceField(
        label="Rôle",
        choices=[(r, r) for r in ROLES_DISPONIBLES],
        widget=_WIDGET_SELECT(),
    )

    class Meta:
        model = User
        fields = ('first_name', 'last_name', 'username', 'password1', 'password2', 'role')

    def clean_first_name(self):
        val = self.cleaned_data.get('first_name', '').strip()
        if not val:
            raise ValidationError("Le prénom est obligatoire.")
        return val

    def clean_last_name(self):
        val = self.cleaned_data.get('last_name', '').strip()
        if not val:
            raise ValidationError("Le nom est obligatoire.")
        return val

    def clean_role(self):
        role = self.cleaned_data.get('role')
        groupe = Group.objects.filter(name=role).first()
        if groupe and groupe.user_set.count() >= MAX_UTILISATEURS_PAR_ROLE:
            raise ValidationError(
                f"Le rôle « {role} » est déjà attribué. "
                f"Cette version autorise {MAX_UTILISATEURS_PAR_ROLE} utilisateur(s) par rôle."
            )
        return role

    def save(self, commit=True):
        user = super().save(commit=False)
        user.first_name = self.cleaned_data['first_name']
        user.last_name = self.cleaned_data['last_name']
        if commit:
            user.save()
            groupe, _ = Group.objects.get_or_create(name=self.cleaned_data['role'])
            user.groups.add(groupe)
        return user


class UtilisateurModificationForm(forms.ModelForm):
    first_name = forms.CharField(label="Prénom", max_length=30, widget=_WIDGET_TEXT())
    last_name = forms.CharField(label="Nom", max_length=150, widget=_WIDGET_TEXT())
    username = forms.CharField(label="Identifiant", widget=_WIDGET_TEXT())
    role = forms.ChoiceField(
        label="Rôle",
        choices=[(r, r) for r in ROLES_DISPONIBLES],
        widget=_WIDGET_SELECT(),
    )
    is_active = forms.BooleanField(
        label="Compte actif",
        required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
    )

    class Meta:
        model = User
        fields = ('first_name', 'last_name', 'username', 'is_active')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.pk:
            groupe_actuel = self.instance.groups.filter(name__in=ROLES_DISPONIBLES).first()
            if groupe_actuel:
                self.fields['role'].initial = groupe_actuel.name

    def clean_role(self):
        role = self.cleaned_data.get('role')
        groupe = Group.objects.filter(name=role).first()
        if groupe:
            autres = groupe.user_set.exclude(pk=self.instance.pk)
            if autres.count() >= MAX_UTILISATEURS_PAR_ROLE:
                raise ValidationError(
                    f"Le rôle « {role} » est déjà attribué à un autre utilisateur."
                )
        return role

    def save(self, commit=True):
        user = super().save(commit=False)
        if commit:
            user.save()
            for r in ROLES_DISPONIBLES:
                g = Group.objects.filter(name=r).first()
                if g:
                    user.groups.remove(g)
            groupe, _ = Group.objects.get_or_create(name=self.cleaned_data['role'])
            user.groups.add(groupe)
        return user


class ReinitialisationMotDePasseForm(SetPasswordForm):
    new_password1 = forms.CharField(
        label="Nouveau mot de passe",
        widget=_WIDGET_PASS(),
    )
    new_password2 = forms.CharField(
        label="Confirmer le nouveau mot de passe",
        widget=_WIDGET_PASS(),
    )
