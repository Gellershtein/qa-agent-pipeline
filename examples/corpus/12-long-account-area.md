# Shop account area (long document)

The account area of the online shop: profile, orders, addresses, wishlist and reviews.

## Requirements

R-1. The sign-in and registration page has two tabs, and the active tab is stored in the address as `?tab=`.
R-2. A user's display name has 2 to 50 characters.
R-3. The avatar is a PNG or JPG file up to 2 MB.
R-4. The user menu shows the name and the links "Orders", "Settings" and "Sign out".
R-5. The page "Orders" lists orders from newest to oldest, 10 per page.
R-6. An order has the statuses "Placed", "Paid", "Shipped" and "Delivered".
R-7. A signed-in user can cancel their own order only in the statuses "Placed" and "Paid"; in any other status the button "Cancel order" is not shown and a direct request is answered with the error "Order cannot be cancelled".
R-8. A cancelled paid order is refunded to the original payment method within 5 working days (Monday to Friday) counted from the cancellation. If that payment method is no longer valid, the refund goes to the store credit of the account.
R-9. The delivery address has the fields country, city, street and postal code; all are required.
R-10. A user can save up to 5 delivery addresses and mark one as the default.
R-11. The wishlist holds up to 50 items; adding the 51st shows "The wishlist is full".
R-12. An item in the wishlist shows its current price and the label "Out of stock" when the stock is 0.
R-13. A product review has a rating from 1 to 5 and a text of up to 1000 characters.
R-14. A user can leave one review per product and can edit it for 14 days.
R-15. Reviews are shown newest first, 5 per page.
R-16. A review with a link in the text waits for moderation and is not shown until approved.
R-17. The footer shows the support email and the link "Contact us", which opens the support form.
R-18. The site language can be English or German; the choice is kept for 1 year in a cookie.
