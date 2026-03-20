"""Sample web app with intentional bugs for testing qabot.

Bugs planted:
1. XSS vulnerability — signup name field renders unsanitized HTML
2. No form validation — signup accepts empty fields
3. Negative quantities — cart allows negative item quantities
4. Empty cart checkout — can place order with nothing in cart
5. No 404 page — unknown routes return a blank 200
"""

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse

app = FastAPI()

# In-memory store
cart_items: list[dict] = []
users: list[dict] = []


def page(title: str, body: str) -> HTMLResponse:
	"""Wrap body HTML in a basic page layout."""
	return HTMLResponse(f"""<!DOCTYPE html>
<html>
<head><title>{title}</title></head>
<body>
	<nav>
		<a href="/">Home</a> |
		<a href="/products">Products</a> |
		<a href="/cart">Cart</a> |
		<a href="/signup">Signup</a> |
		<a href="/login">Login</a> |
		<a href="/checkout">Checkout</a>
	</nav>
	<hr>
	{body}
</body>
</html>""")


@app.get('/')
async def home():
	return page('Home', '<h1>Welcome to BugShop</h1><p>The buggiest store on the web.</p>')


@app.get('/products')
async def products():
	return page('Products', """
		<h1>Products</h1>
		<div>
			<h3>Wireless Headphones</h3>
			<p>Price: $49.99</p>
			<form method="post" action="/cart/add">
				<input type="hidden" name="product" value="Wireless Headphones">
				<input type="hidden" name="price" value="49.99">
				<label>Quantity: <input type="number" name="quantity" value="1"></label>
				<button type="submit">Add to Cart</button>
			</form>
		</div>
		<div>
			<h3>USB-C Cable</h3>
			<p>Price: $9.99</p>
			<form method="post" action="/cart/add">
				<input type="hidden" name="product" value="USB-C Cable">
				<input type="hidden" name="price" value="9.99">
				<label>Quantity: <input type="number" name="quantity" value="1"></label>
				<button type="submit">Add to Cart</button>
			</form>
		</div>
	""")


@app.post('/cart/add')
async def add_to_cart(product: str = Form(...), price: float = Form(...), quantity: int = Form(...)):
	# BUG: No validation on quantity — negative numbers accepted
	cart_items.append({'product': product, 'price': price, 'quantity': quantity})
	total = sum(item['price'] * item['quantity'] for item in cart_items)
	return page('Cart', f"""
		<h1>Added to Cart</h1>
		<p>{product} x{quantity} added.</p>
		<p>Cart total: ${total:.2f}</p>
		<a href="/cart">View Cart</a> | <a href="/products">Continue Shopping</a>
	""")


@app.get('/cart')
async def view_cart():
	if not cart_items:
		items_html = '<p>Your cart is empty.</p>'
	else:
		items_html = '<ul>'
		for item in cart_items:
			items_html += f'<li>{item["product"]} x{item["quantity"]} — ${item["price"] * item["quantity"]:.2f}</li>'
		items_html += '</ul>'
	total = sum(item['price'] * item['quantity'] for item in cart_items)
	return page('Cart', f"""
		<h1>Shopping Cart</h1>
		{items_html}
		<p><strong>Total: ${total:.2f}</strong></p>
		<a href="/checkout">Proceed to Checkout</a>
	""")


@app.get('/checkout')
async def checkout_page():
	# BUG: No check for empty cart — allows checkout with nothing
	total = sum(item['price'] * item['quantity'] for item in cart_items)
	return page('Checkout', f"""
		<h1>Checkout</h1>
		<p>Order total: ${total:.2f}</p>
		<form method="post" action="/checkout">
			<label>Name: <input type="text" name="name"></label><br>
			<label>Email: <input type="text" name="email"></label><br>
			<button type="submit">Place Order</button>
		</form>
	""")


@app.post('/checkout')
async def place_order(name: str = Form(''), email: str = Form('')):
	# BUG: No validation — accepts empty name/email
	total = sum(item['price'] * item['quantity'] for item in cart_items)
	cart_items.clear()
	return page('Order Confirmed', f"""
		<h1>Order Confirmed!</h1>
		<p>Thank you, {name or 'Guest'}!</p>
		<p>Total charged: ${total:.2f}</p>
		<p>Confirmation sent to: {email or 'no email provided'}</p>
		<a href="/">Back to Home</a>
	""")


@app.get('/signup')
async def signup_page():
	return page('Signup', """
		<h1>Create Account</h1>
		<form method="post" action="/signup">
			<label>Name: <input type="text" name="name"></label><br>
			<label>Email: <input type="text" name="email"></label><br>
			<label>Password: <input type="password" name="password"></label><br>
			<button type="submit">Sign Up</button>
		</form>
	""")


@app.post('/signup')
async def signup(name: str = Form(''), email: str = Form(''), password: str = Form('')):
	# BUG: No validation — accepts empty fields
	# BUG: XSS — name is rendered unsanitized
	users.append({'name': name, 'email': email, 'password': password})
	return page('Welcome', f"""
		<h1>Welcome, {name}!</h1>
		<p>Account created for {email}.</p>
		<a href="/login">Go to Login</a>
	""")


@app.get('/login')
async def login_page():
	return page('Login', """
		<h1>Login</h1>
		<form method="post" action="/login">
			<label>Email: <input type="text" name="email"></label><br>
			<label>Password: <input type="password" name="password"></label><br>
			<button type="submit">Login</button>
		</form>
	""")


@app.post('/login')
async def login(email: str = Form(''), password: str = Form('')):
	# Simple check — no rate limiting, no lockout
	for user in users:
		if user['email'] == email and user['password'] == password:
			return page('Dashboard', f"""
				<h1>Dashboard</h1>
				<p>Welcome back, {user['name']}!</p>
			""")
	return page('Login Failed', """
		<h1>Login Failed</h1>
		<p>Invalid email or password.</p>
		<a href="/login">Try Again</a>
	""")


if __name__ == '__main__':
	import uvicorn

	uvicorn.run(app, host='127.0.0.1', port=8000)
