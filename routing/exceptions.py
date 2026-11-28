"""
Custom exception handlers for the routing API.
"""

from rest_framework.views import exception_handler
from rest_framework.response import Response
from rest_framework import status


def custom_exception_handler(exc, context):
    """
    Custom exception handler that returns structured JSON error responses.
    """
    # Call REST framework's default exception handler first
    response = exception_handler(exc, context)

    if response is not None:
        # Customize the response format
        custom_response_data = {
            'error': str(exc.detail) if hasattr(exc, 'detail') else str(exc),
            'error_type': exc.__class__.__name__,
            'status_code': response.status_code,
        }
        
        # Include details if available
        if hasattr(exc, 'detail') and isinstance(exc.detail, dict):
            custom_response_data['details'] = exc.detail
        
        response.data = custom_response_data

    return response
