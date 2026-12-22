# Product search with filters

R-1. The search box accepts 2 to 64 characters; a shorter query shows "Type at least 2 characters".
R-2. The results list shows 20 items per page with page navigation.
R-3. The filter "Price" takes a minimum and a maximum, both optional, whole numbers from 0 to 100000, bounds included. If the minimum is greater than the maximum, the page shows "Minimum must not exceed maximum" and the price filter is not applied.
R-4. The filter "Category" allows several values at once; items of any selected category are shown.
R-5. Filters combine with the search query using AND.
R-6. The sort order can be "Relevance", "Price: low to high" or "Price: high to low"; the default is "Relevance".
R-7. When nothing matches, the page shows "Nothing found" and the button "Reset filters".
