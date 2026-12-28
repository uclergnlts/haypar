from django.db import models

from apps.core.models import BaseModel

MAMMAL, POULTRY = "mammal", "poultry"


class Province(BaseModel):
    code = models.CharField(max_length=2, unique=True)
    name = models.CharField(max_length=40)
    pilot = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class District(BaseModel):
    province = models.ForeignKey(Province, on_delete=models.PROTECT, related_name="districts")
    name = models.CharField(max_length=60)
    lat = models.FloatField(null=True, blank=True)
    lon = models.FloatField(null=True, blank=True)
    source_version = models.CharField(max_length=40)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["province", "name"], name="district_unique_name"),
            models.CheckConstraint(
                condition=(models.Q(lat__isnull=True, lon__isnull=True))
                | (models.Q(lat__gte=35, lat__lte=43, lon__gte=25, lon__lte=45)),
                name="district_coords_in_tr",
            ),
        ]

    def __str__(self):
        return f"{self.name}/{self.province.name}"

    @property
    def has_coords(self):
        return self.lat is not None and self.lon is not None


class Species(BaseModel):
    GROUPS = [(MAMMAL, "Memeli"), (POULTRY, "Kanatlı")]
    slug = models.SlugField(unique=True, max_length=20)
    title = models.CharField(max_length=30)
    group = models.CharField(max_length=10, choices=GROUPS)
    position = models.PositiveSmallIntegerField(default=0)
    enabled = models.BooleanField(default=True)

    class Meta:
        ordering = ["position"]

    def __str__(self):
        return self.title

    @property
    def unit(self):
        return "baş" if self.group == MAMMAL else "adet"


class Breed(BaseModel):
    species = models.ForeignKey(Species, on_delete=models.PROTECT, related_name="breeds")
    slug = models.SlugField(max_length=30)
    title = models.CharField(max_length=40)
    position = models.PositiveSmallIntegerField(default=0)
    enabled = models.BooleanField(default=True)

    class Meta:
        ordering = ["position", "title"]
        constraints = [models.UniqueConstraint(fields=["species", "slug"], name="breed_unique_slug")]

    def __str__(self):
        return self.title
