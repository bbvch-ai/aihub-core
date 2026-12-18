from typing import Final

# The tenant label for storage no tenant can be charged for: a database no tenant can access, the memories of a user who
# belongs to no tenant. Booking it to the instance keeps the tenants' figures adding up to the instance total.
INSTANCE_TENANT: Final = "instance"
