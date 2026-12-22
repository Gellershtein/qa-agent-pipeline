# Catalog REST API

Base URL: `https://api.example.com`. All requests and responses are JSON. Requests carry the header `Authorization: Bearer <token>`.

R-1. `GET /v1/products` returns a page of products: `{"items": [...], "page": 1, "total": 120}`; query parameters `page` (default 1) and `size` (1 to 50, default 20).
R-2. `GET /v1/products/{id}` returns one product with the fields `id`, `name`, `price`, `stock`; an unknown id gives 404.
R-3. `POST /v1/products` creates a product from `name` (1 to 100 characters) and `price` (greater than 0); the answer is 201 with the created product. The role `manager` is required.
R-4. A request with a missing or invalid field gives 400 with `{"error": "validation", "field": "<name>"}`.
R-5. A request without a token or with an expired one gives 401; a token without the needed role gives 403.
R-6. `DELETE /v1/products/{id}` removes the product and gives 204; a second call for the same id gives 404. The role `manager` is required.
R-7. More than 100 requests per minute from one token give 429 with the header `Retry-After`.
R-8. When several rules apply to one request, they are checked in this order: 401 (token), 403 (role), 400 (validation), 404 (unknown id); the first failing rule decides the answer.
