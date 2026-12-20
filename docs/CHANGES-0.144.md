# Changes in 0.144: blood charges

Blood is one of the dearer things a hospital gives, and a unit that never reaches the bill is money lost twice: once for the blood and once for
the work around it. This version closes the gap left by 0.142.

## What changes

- **Prices** on the blood fridge page: a manager sets the price of one unit of each product (red cells, whole blood, fresh frozen plasma,
  platelets, cryoprecipitate). Everyone can see the prices; only a manager can change them.
- **A unit given is charged**: when a transfusion ends, given in full or stopped after the start (for a reaction or another reason), the price of
  the product goes on the person's account as finished work called "Blood unit", dated the day the transfusion ended. Balances, invoices,
  statements and claims see it like any other work. The person's Blood tab shows what was charged.

## Rules the code keeps

- One charge per unit, made when the transfusion ends; a unit marked as not used is not charged.
- A product with no price, or a price of zero, makes no charge.
- A closed accounting period refuses the charge, and then the transfusion cannot be ended with that date either; the books must be opened first.
- The audit trail records that a price was set and for which product.

## Not in this version

- No charge for the grouping, the crossmatch or the bedside work; a clinic that charges for those can add them as treatment as before.
- No payer price lists for blood beyond the usual treatment price lists.

Tests: `tests/test_v144.py` (5). All 14 deliberate breaks of the new code are caught (four only after tests were added: who last set a price, the audit detail, the date of a charge recorded the next day, and who made it).
